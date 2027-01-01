import { messages } from "../messages";
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import type { CriterionEntry, InputFileInfo, SkyDome } from "../api_client/client";
import { surfaceSetDrawingOf } from "../steps/surface_set_drawing";
import { decodeCarvedByCriterion } from "../viewer/carved_by_criterion_decoder";
import { cividis } from "../viewer/colour_scales";
import { packCarvedByCriterion } from "../viewer/packed_results_for_test";
import type { ScorePoints } from "../viewer/score_points_decoder";
import { FakeViewerScene, pretendTheBrowserHasWebGl } from "../viewer/fake_scene_for_test";
import { click, movePointer, renderForTest, type, type RenderedOverlay } from "./render_for_test";
import { FAINT_SET_OPACITY, type InspectLayerFile } from "../viewer/layers";
import { layerHooks } from "../viewer/layer_hooks";
import { NO_VIEWER_RESULTS, type InspectView, type SurfaceSetsDrawing, type ViewerPaneProps, type ViewPainting } from "./viewer_pane_types";
import { leftInsetOf } from "./panels_over_view";
import { skippedSurfacesLine } from "./pane_menus";
import { ViewerPane } from "./ViewerPane";
import type { BandPainting } from "../view_features/painting";
import { BandPainter } from "../view_features/use_band_painting";

vi.mock("../viewer/scene", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/scene")>()), ViewerScene: (await import("../viewer/fake_scene_for_test")).FakeViewerScene,
}));

let rendered: RenderedOverlay | null = null;

beforeEach(() => pretendTheBrowserHasWebGl());

afterEach(() => {
  rendered?.unmount();
  rendered = null;
  vi.restoreAllMocks();
  window.localStorage.clear();
});

const SKY_DOME: SkyDome = { directions: [[0, 0, 1], [0, 1, 0.2]], solid_angles: [0.1, 0.1], weights: [0.2, 1.4] };

// The project's surface sets, and a Views criterion with one test surface set and one view target set, as surfaceSetDrawingOf makes them
const SETS: InputFileInfo[] = [
  { name: "daylight.obj", triangle_count: 12, shown_name: "daylight" },
  { name: "church.obj", triangle_count: 12, shown_name: "church" },
  { name: "pv.obj", triangle_count: 12, shown_name: "pv" },
];
const VIEWS: CriterionEntry = { id: "1", name: "Views", named_by_user: true, colour: "#4477aa", bypassed: false, energy_weighted: false, view_look_at: "targets",
                                test_surface_files: ["daylight.obj"], view_target_files: ["church.obj"], settings: { mode: "view" } };
const ALL_FILES = SETS.map(({ name }) => name);
/** The drawing of *sets* for *criterion* with the files *hidden* unticked; each set is a thin box. */
const setsOf = (criterion: CriterionEntry | null, hidden: readonly string[] = [], sets: InputFileInfo[] = SETS): SurfaceSetsDrawing =>
  surfaceSetDrawingOf(sets, criterion, new Set(hidden), Object.fromEntries(sets.map(({ name }) => [name, new THREE.BoxGeometry(1, 1, 0.1)])));
const NO_SETS = setsOf(null, [], []);

function viewWithSkyDome(mode: string): ViewerPaneProps {
  return {
    maxVolume: null, surfaceSets: NO_SETS, sunPath: null, hemisphere: { centre: [0, 0, 0], radius: 30 }, maxVolumeAppearance: "ghost",
    shownByDefault: ["sky_dome"], northDegrees: 0, framingRequest: 0, centreContent: null, mode, analysisCurrent: true,
    results: { ...NO_VIEWER_RESULTS, skyDome: SKY_DOME },       // the score points have not loaded (yet)
  };
}

test("the sky dome legend names the weights of the mode in plain words, with their unit, before the score points have loaded", () => {
  rendered = renderForTest(<ViewerPane {...viewWithSkyDome("daylight")} />);
  expect(FakeViewerScene.latest!.layersWithObjects()).toEqual(["sky_dome"]);
  const legendTitle = () => rendered!.container.querySelector(".viewer-legend h3")!.textContent;
  expect(legendTitle()).toBe("Share of the overcast sky in each patch");
  const titles = Object.fromEntries(["irradiance", "benefit", "radiative_cooling"].map((mode) => {
    rendered!.rerender(<ViewerPane {...viewWithSkyDome(mode)} />);
    return [mode, legendTitle()];
  }));
  expect(titles).toEqual({ irradiance: "Solar energy from each sky patch, kWh/m²", benefit: "Useful solar heat from each sky patch, kWh/m²",
                           radiative_cooling: "Share of the night sky cooling in each patch" });
  for (const title of Object.values(titles)) expect(title).not.toMatch(/relative|dimensionless|CIE/);
});

test("the sky dome legend of a mode without sky weights (the form left the analysed mode) has no unit and no dangling comma", () => {
  rendered = renderForTest(<ViewerPane {...viewWithSkyDome("time-based")} />);
  expect(rendered.container.querySelector(".viewer-legend h3")!.textContent).toBe("Sky patch weight");
});

/** Score points of a daylight analysis without a carving: their header names the mode of the analysis. */
const DAYLIGHT_SCORE_POINTS: ScorePoints = {
  header: { origin: [0, 0, 0], shape: [1, 1, 1], voxel_size: 1, mode: "daylight", scores_kind: "weighted_sum",
            weight_unit: "share of the CIE overcast sky (sums to 1)", score_unit: "m²",
            score_min: 0, score_max: 1, compared_score_max: null, occupied_count: 1, point_count: 1, thinning_step: 1, has_mask: false, has_compared_scores: false },
  indices: Uint32Array.from([0]), scores: Float32Array.from([0.5]), kept: null, comparedScores: null,
};

/** A view criterion's carving: one kept voxel with a view score of 0.5 m² that blocks a test point 5 m up (its compared value). */
const VIEW_SCORE_POINTS: ScorePoints = {
  header: { ...DAYLIGHT_SCORE_POINTS.header, mode: "view", scores_kind: "violation_count", weight_unit: "", score_unit: "m²", score_max: 12,
            compared_score_max: 12, has_mask: true, has_compared_scores: true },
  indices: Uint32Array.from([0]), scores: Float32Array.from([0.5]), kept: Uint8Array.from([1]), comparedScores: Float32Array.from([5]),
};
const VIEW_CARVING = {
  threshold_value: 12, voxels_occupied: 1, voxels_kept: 1, voxels_removed: 0, retention_pct: 100,
  carve_above_extra_voxels_removed: 0, slope_limit_extra_voxels_removed: 0, performance_measure_missing: false,
};
const VIEW_SUMMARY = { looks_at: "features" as const, view_kept: 1, view_kept_start: 1, points_with_view: 1, points_without_view_left: 0, regions: [], by_height: [] };

function viewCarvingLegend(view: object, scorePoints: ScorePoints = VIEW_SCORE_POINTS, thresholdValue = 12) {
  const props: ViewerPaneProps = { ...viewWithSkyDome("view"), shownByDefault: ["kept_voxels"], results: {
    ...NO_VIEWER_RESULTS, scorePoints, carving: { ...VIEW_CARVING, threshold_value: thresholdValue, view: { ...VIEW_SUMMARY, ...view } } } };
  rendered = renderForTest(<ViewerPane {...props} />);
  return rendered.container.querySelector(".viewer-legend")!.textContent!;
}

const heightRule = (fromM: number) => ({ counted: { from_m: fromM, points: 3, view_kept: 1 },
                                         curve: { against: "height_m", chosen: fromM, before_slope_limit: false, points: [] } });

/** The colour of the one kept voxel the pane drew. */
function keptVoxelColour(): string {
  const colour = new THREE.Color();
  (FakeViewerScene.latest!.layers.get("kept_voxels") as THREE.InstancedMesh).getColorAt(0, colour);
  return colour.getHexString();
}
/** The colour of a value over 0 to *high*, binned as the kept voxels layer bins it. */
const rampColour = (value: number, high: number) => new THREE.Color(cividis((Math.floor((value / high) * 256) + 0.5) / 256)).getHexString();

const VIEW_RESULTS = { ...NO_VIEWER_RESULTS, scorePoints: VIEW_SCORE_POINTS, carving: { ...VIEW_CARVING, view: { ...VIEW_SUMMARY, curve: null, counted: null } } };

test("under Whole view the kept voxels are coloured by the highest test point they block, over 0 to the height, and the legend says so", () => {
  const text = viewCarvingLegend(heightRule(12));
  expect(text).toContain("Highest test point each voxel blocks, m");
  expect(text).toContain("Kept voxels. Voxels that block a test point at 12\u00a0m or higher were removed.");
  expect(text).not.toContain("m\u00b2");
  expect(rendered!.container.querySelector(".viewer-legend-ramp-ends")!.textContent).toBe("012");
  expect(keptVoxelColour()).toBe(rampColour(5, 12));                     // the height 5 m, not the score 0.5 m²
});

test("under Whole view at 0 m, or with no kept voxel on a sight line, the kept voxels are one colour and the legend has no ramp", () => {
  const lowColour = new THREE.Color(cividis(0)).getHexString();
  // At 0 m the kept voxels block no test point: the comparison keeps only values below 0
  const atZero = viewCarvingLegend(heightRule(0), { ...VIEW_SCORE_POINTS, comparedScores: Float32Array.from([-1]) }, 0);
  expect(atZero).toContain("Kept voxels");
  expect(atZero).not.toContain("Highest test point");
  expect(rendered!.container.querySelector(".viewer-legend-ramp")).toBeNull();
  expect(keptVoxelColour()).toBe(lowColour);
  rendered!.unmount();
  // From 12 m, a kept voxel that blocks no test point (-1), or one of a kept volume (minus infinity)
  for (const compared of [-1, -Infinity]) {
    const text = viewCarvingLegend(heightRule(12), { ...VIEW_SCORE_POINTS, comparedScores: Float32Array.from([compared]) });
    expect(text).not.toContain("Highest test point");
    expect(rendered!.container.querySelector(".viewer-legend-ramp")).toBeNull();
    expect(keptVoxelColour()).toBe(lowColour);
    rendered!.unmount();
  }
  rendered = null;
});

test("under Share of the view the kept voxels keep the view score in square metres, over 0 to the cutoff", () => {
  const text = viewCarvingLegend({ curve: { against: "view_kept", chosen: 0.75, before_slope_limit: false, points: [] } });
  expect(text).toContain("View each voxel hides, m\u00b2");
  expect(text).toContain("Voxels with a score above 12\u00a0m\u00b2 were removed.");
  expect(keptVoxelColour()).toBe(rampColour(0.5, 12));                   // the score, not the compared value
});

test("the sky dome keeps the words of the mode it was analysed in after the mode changes, or says no mode when that is not known", () => {
  const legendTitle = () => rendered!.container.querySelector(".viewer-legend h3")!.textContent;
  const analysedInDaylight = { ...viewWithSkyDome("irradiance"), analysisCurrent: false };
  rendered = renderForTest(<ViewerPane {...analysedInDaylight} results={{ ...NO_VIEWER_RESULTS, skyDome: SKY_DOME, scorePoints: DAYLIGHT_SCORE_POINTS }} />);
  expect(legendTitle()).toBe("Share of the overcast sky in each patch");       // Solar energy chosen since: the dome is daylight's
  rendered.rerender(<ViewerPane {...analysedInDaylight} />);                     // the score points are not there
  expect(legendTitle()).toBe("Sky patch weight");
  rendered.rerender(<ViewerPane {...analysedInDaylight} analysisCurrent />);     // the analysis is of the mode the form shows
  expect(legendTitle()).toBe("Solar energy from each sky patch, kWh/m²");
});

test("the sky dome shows after a run; hidden by the user it stays hidden, across steps and later views on this computer, until shown again", () => {
  const skyDomeEntry = () => backdropBox("Sky dome");
  rendered = renderForTest(<ViewerPane {...viewWithSkyDome("daylight")} />);
  expect(FakeViewerScene.latest!.visibleLayers.has("sky_dome")).toBe(true);
  openBackdrop();
  click(skyDomeEntry());
  expect(FakeViewerScene.latest!.visibleLayers.has("sky_dome")).toBe(false);
  rendered.rerender(<ViewerPane {...viewWithSkyDome("daylight")} shownByDefault={["sky_dome", "test_surfaces"]} />);      // another step
  expect(FakeViewerScene.latest!.visibleLayers.has("sky_dome")).toBe(false);
  rendered.unmount();
  rendered = renderForTest(<ViewerPane {...viewWithSkyDome("daylight")} />);                                           // a later view
  expect(FakeViewerScene.latest!.visibleLayers.has("sky_dome")).toBe(false);
  openBackdrop();
  click(skyDomeEntry());
  expect(FakeViewerScene.latest!.visibleLayers.has("sky_dome")).toBe(true);
  rendered.unmount();
  rendered = renderForTest(<ViewerPane {...viewWithSkyDome("daylight")} />);
  expect(FakeViewerScene.latest!.visibleLayers.has("sky_dome")).toBe(true);
});

test("Simulate's study dome neither reads nor writes the choice to hide the analysis' sky dome", () => {
  const skyDomeEntry = () => backdropBox("Sky dome");
  window.localStorage.setItem("usc.skyDomeHidden", "true");
  rendered = renderForTest(<ViewerPane {...viewWithSkyDome("daylight")} skyDomeChoiceRemembered={false} />);
  expect(FakeViewerScene.latest!.visibleLayers.has("sky_dome")).toBe(true);           // the step shows it: the stored choice is not read
  openBackdrop();
  click(skyDomeEntry());
  click(skyDomeEntry());
  expect(window.localStorage.getItem("usc.skyDomeHidden")).toBe("true");             // nor written
});

test("an error of the scene that is not a missing WebGL is logged, and the view does not claim WebGL is missing", () => {
  const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => ({}) as RenderingContext);     // WebGL is there
  const fault = new Error("a fault of the scene");
  FakeViewerScene.constructorError = fault;
  rendered = renderForTest(<ViewerPane {...viewWithSkyDome("daylight")} />);
  expect(consoleError).toHaveBeenCalledWith(fault);
  expect(rendered.container.querySelector(".viewer-unavailable")).toBeNull();
});

test("the view starts with the ground aid chosen last on this computer, and the toolbar button moves the scene to the next one", () => {
  window.localStorage.setItem("usc.groundAid", "compass_ring");
  rendered = renderForTest(<ViewerPane {...viewWithSkyDome("daylight")} />);
  expect(FakeViewerScene.latest!.groundAid).toBe("compass_ring");
  click(rendered.container.querySelector(".viewer-ground-aid-button")!);
  expect(FakeViewerScene.latest!.groundAid).toBe("off");
  expect(window.localStorage.getItem("usc.groundAid")).toBe("off");
});

test("while a dimmed result is shown, a stamp at the top of the view says it is out of date, or being updated during a run; nothing to dismiss", () => {
  const stamp = () => rendered!.container.querySelector(".viewer-out-of-date");
  rendered = renderForTest(<ViewerPane {...viewWithSkyDome("daylight")} />);
  expect(stamp()).toBeNull();                                                    // current results: no stamp
  rendered.rerender(<ViewerPane {...viewWithSkyDome("daylight")} dimmedLayers={["sky_dome"]} outOfDateNote={messages.viewerStampOutOfDateNotes.simulate} />);
  expect(stamp()!.getAttribute("role")).toBe("status");
  expect(stamp()!.textContent).toBe("Out of date" + "This result does not match the current settings. Run the study again.");
  expect(stamp()!.querySelector("button")).toBeNull();
  rendered.rerender(<ViewerPane {...viewWithSkyDome("daylight")} dimmedLayers={["sky_dome"]} runProgress={0.4} />);
  expect(stamp()!.textContent).toBe("Updating" + "A new result is being calculated.");
  // A dimmed layer that is not shown (another step's, or hidden in the Layers menu) brings no stamp.
  rendered.rerender(<ViewerPane {...viewWithSkyDome("daylight")} dimmedLayers={["envelope"]} />);
  expect(stamp()).toBeNull();
  rendered.rerender(<ViewerPane {...viewWithSkyDome("daylight")} shownByDefault={[]} dimmedLayers={["sky_dome"]} />);
  expect(stamp()).toBeNull();
});

test("with context and terrain, the layers menu lists them after the test surfaces, shown as the step asks", async () => {
  const { BoxGeometry } = await import("three");
  const { LAYERS_SHOWN_IN_INPUTS, LAYERS_SHOWN_IN_STEP } = await import("../workspace/workspace_layers");
  rendered = renderForTest(<ViewerPane {...viewWithSkyDome("daylight")} surfaceSets={setsOf(null)} context={new BoxGeometry(2, 2, 2)}
                                       terrain={new BoxGeometry(50, 50, 0.1)} shownByDefault={LAYERS_SHOWN_IN_INPUTS} />);
  expect(FakeViewerScene.latest!.layersWithObjects()).toEqual(expect.arrayContaining(["context", "terrain"]));
  expect(FakeViewerScene.latest!.visibleLayers.has("context")).toBe(true);
  expect(FakeViewerScene.latest!.visibleLayers.has("terrain")).toBe(true);
  click(rendered.container.querySelector<HTMLButtonElement>(".viewer-layers-menu > button")!);
  const names = [...rendered.container.querySelectorAll(".viewer-layers-panel > li > .viewer-layer-row label")].map((label) => label.textContent);
  expect(names.slice(0, 3)).toEqual(["Surface sets", "Context", "Terrain"]);
  for (const step of Object.values(LAYERS_SHOWN_IN_STEP)) expect(step).toEqual(expect.arrayContaining(["context", "terrain"]));
});

const CRITERIA = [
  { id: "1", name: "Winter sun on facades", colour: "#4477aa" },
  { id: "2", name: "Spring sun on windows", colour: "#ee6677" },
  { id: "3", name: "Daylight on roofs", colour: "#228833" },
];
// Two voxels of a (2, 2, 1) grid were carved: one by the first criterion that was on (id 1), one by the second (id 3).
const CARVED_BY = decodeCarvedByCriterion(packCarvedByCriterion([2, 2, 1], ["1", "3"], [0, 1, 2, 0]));

function viewCarvedBy(shownByDefault: ViewerPaneProps["shownByDefault"]): ViewerPaneProps {
  return { ...viewWithSkyDome("daylight"), shownByDefault, results: { ...NO_VIEWER_RESULTS, carvedByCriterion: CARVED_BY }, criteria: CRITERIA };
}

const hexOf = (colour: string) => new THREE.Color(colour).getHexString();

test("test the carved-by-criterion layer colours each voxel by its criterion", () => {
  rendered = renderForTest(<ViewerPane {...viewCarvedBy([])} />);
  expect(FakeViewerScene.latest!.layers.get("carved_by_criterion") ?? null).toBeNull();   // hidden: not built until the Layers menu turns it on
  click(rendered.container.querySelector<HTMLButtonElement>(".viewer-layers-menu > button")!);
  const entry = [...rendered.container.querySelectorAll<HTMLLabelElement>(".viewer-layers-panel label")].find((label) => label.textContent === "Removed voxels, by criterion")!;
  click(entry.querySelector("input")!);
  expect(FakeViewerScene.latest!.visibleLayers.has("carved_by_criterion")).toBe(true);
  const layer = FakeViewerScene.latest!.layers.get("carved_by_criterion") as THREE.InstancedMesh;
  const colourOf = (voxel: number) => {
    const colour = new THREE.Color();
    layer.getColorAt(voxel, colour);
    return colour.getHexString();
  };
  expect(layer.count).toBe(2);
  expect([colourOf(0), colourOf(1)]).toEqual([hexOf("#4477aa"), hexOf("#228833")]);      // the criteria 1 and 3, in their own colours
  click(entry.querySelector("input")!);                                                    // hidden again: the cubes are dropped
  expect(FakeViewerScene.latest!.layers.get("carved_by_criterion") ?? null).toBeNull();
});

test("test the legend names each criterion", () => {
  rendered = renderForTest(<ViewerPane {...viewCarvedBy([])} />);
  expect(rendered.container.querySelector(".viewer-legend")).toBeNull();                  // hidden layer, no legend
  rendered.rerender(<ViewerPane {...viewCarvedBy(["carved_by_criterion"])} />);
  const items = [...rendered.container.querySelectorAll<HTMLElement>(".viewer-legend .viewer-criterion-legend li")];
  expect(items.map((item) => item.textContent)).toEqual(["Winter sun on facades", "Daylight on roofs"]);      // the criteria that were on, not criterion 2
  expect(items.map((item) => item.querySelector<HTMLElement>(".viewer-criterion-swatch")!.style.backgroundColor)).toEqual(["rgb(68, 119, 170)", "rgb(34, 136, 51)"]);
});

const menuEntries = () => [...rendered!.container.querySelectorAll<HTMLLIElement>(".viewer-layers-panel li")];
const layerNames = () => [...rendered!.container.querySelectorAll(".viewer-layers-panel > li > .viewer-layer-row label")].map((label) => label.textContent);
const openLayersMenu = () => click(rendered!.container.querySelector<HTMLButtonElement>(".viewer-layers-menu > button")!);
const surfaceSetsView = (surfaceSets: SurfaceSetsDrawing, onChange = vi.fn()): ViewerPaneProps =>
  ({ ...viewWithSkyDome("daylight"), results: NO_VIEWER_RESULTS, shownByDefault: ["test_surfaces"], surfaceSets, onSurfaceSetsShownChange: onChange });
const materialOf = (object: THREE.Object3D) => (object as THREE.Mesh).material as THREE.MeshLambertMaterial;
const surfacesLayer = () => FakeViewerScene.latest!.layers.get("test_surfaces") ?? null;
const surfaceMeshes = () => surfacesLayer()!.children.map((child) => ({ name: child.name, colour: materialOf(child).color.getHexString(), opacity: materialOf(child).opacity }));
const setRows = () => [...rendered!.container.querySelectorAll<HTMLLIElement>(".viewer-layer-parts li")];
const setMarks = () => setRows().map((row) => row.querySelector<HTMLElement>(".viewer-set-mark"));
const entryInput = () => menuEntries()[0].querySelector("input")!;
const inputsChecked = () => menuEntries().map((item) => item.querySelector("input")!.checked);
const GREY = "#56606a", ACCENT = "#2f5d7c";
function setColourTokens() {
  document.documentElement.style.setProperty("--colour-test-surface-unused", GREY);
  document.documentElement.style.setProperty("--colour-accent", ACCENT);
}

test("the sets a criterion uses are filled in its colour, the others faint; with no criterion all are plain in the accent colour", () => {
  setColourTokens();
  rendered = renderForTest(<ViewerPane {...surfaceSetsView(setsOf(VIEWS))} />);
  // daylight is the criterion's test surface, church its view target (drawn by the view targets), pv a set it does not use
  expect(surfaceMeshes()).toEqual([{ name: "used", colour: hexOf("#4477aa"), opacity: 1 }, { name: "unused", colour: hexOf(GREY), opacity: FAINT_SET_OPACITY }]);
  openLayersMenu();
  expect(setMarks().map((mark) => mark!.className)).toEqual(["viewer-set-mark viewer-set-mark-filled", "viewer-set-mark viewer-set-mark-hatched",
                                                             "viewer-set-mark viewer-set-mark-faint"]);
  expect([setMarks()[0]!.style.backgroundColor, setMarks()[1]!.style.borderColor, setMarks()[2]!.style.backgroundColor])
    .toEqual(["rgb(68, 119, 170)", "rgb(68, 119, 170)", "rgb(86, 96, 106)"]);
  expect(setRows().map((row) => row.querySelector("label")!.title)).toEqual(["daylight: test surface of Views", "church: view target of Views", "pv: not used by Views"]);
  const describedBy = (row: Element) => document.getElementById(row.querySelector("input")!.getAttribute("aria-describedby")!)?.textContent;
  expect(setRows().map(describedBy)).toEqual(["daylight: test surface of Views", "church: view target of Views", "pv: not used by Views"]);   // what a screen reader adds to the name
  rendered.rerender(<ViewerPane {...surfaceSetsView(setsOf(null))} />);
  expect(surfaceMeshes()).toEqual([{ name: "plain", colour: hexOf(ACCENT), opacity: 1 }]);
  expect(setMarks()).toEqual([null, null, null]);
  expect(setRows().map((row) => row.querySelector("label")!.title)).toEqual(["daylight", "church", "pv"]);
});

test("the Surface sets entry has a row per set, from one set up, in the order given", () => {
  rendered = renderForTest(<ViewerPane {...surfaceSetsView(setsOf(VIEWS, [], [SETS[2]]))} />);
  openLayersMenu();
  expect(menuEntries().map((item) => item.querySelector("label")!.textContent)).toEqual(["Surface sets", "pv"]);
  rendered.rerender(<ViewerPane {...surfaceSetsView(setsOf(VIEWS, [], [SETS[2], SETS[0], SETS[1]]))} />);
  expect(menuEntries().map((item) => item.querySelector("label")!.textContent)).toEqual(["Surface sets", "pv", "daylight", "church"]);
  expect(inputsChecked()).toEqual([true, true, true, true]);
  rendered.rerender(<ViewerPane {...surfaceSetsView(NO_SETS)} />);
  expect(rendered.container.querySelector(".viewer-layers-menu")).toBeNull();         // a project without sets has no entry
});

test("a row's tick shows or hides that set; the entry's tick hides the layer and brings back the rows as they were", () => {
  const onChange = vi.fn();
  rendered = renderForTest(<ViewerPane {...surfaceSetsView(setsOf(VIEWS), onChange)} />);
  openLayersMenu();
  click(setRows()[2].querySelector("input")!);
  expect(onChange).toHaveBeenLastCalledWith(["pv.obj"], false);
  rendered.rerender(<ViewerPane {...surfaceSetsView(setsOf(VIEWS, ["pv.obj"]), onChange)} />);
  expect(surfaceMeshes().map(({ name }) => name)).toEqual(["used"]);
  expect([inputsChecked(), entryInput().indeterminate]).toEqual([[true, true, true, false], true]);
  click(setRows()[2].querySelector("input")!);
  expect(onChange).toHaveBeenLastCalledWith(["pv.obj"], true);
  onChange.mockClear();
  click(entryInput());
  expect(FakeViewerScene.latest!.visibleLayers.has("test_surfaces")).toBe(false);
  expect([inputsChecked(), entryInput().indeterminate]).toEqual([[false, false, false, false], false]);
  click(entryInput());
  expect(FakeViewerScene.latest!.visibleLayers.has("test_surfaces")).toBe(true);
  expect(inputsChecked()).toEqual([true, true, true, false]);          // pv stays unticked
  expect(onChange).not.toHaveBeenCalled();                             // the rows' own ticks were not written
});

test("with the layer hidden, ticking a row shows that set alone, also after other rows were unticked", () => {
  const onChange = vi.fn();
  rendered = renderForTest(<ViewerPane {...surfaceSetsView(setsOf(VIEWS), onChange)} shownByDefault={[]} />);
  openLayersMenu();
  expect(inputsChecked()).toEqual([false, false, false, false]);        // the layer is not shown in this step
  click(setRows()[1].querySelector("input")!);
  expect(onChange.mock.calls).toEqual([[["daylight.obj", "pv.obj"], false], [["church.obj"], true]]);
  expect(FakeViewerScene.latest!.visibleLayers.has("test_surfaces")).toBe(true);
  // pv unticked before the layer was hidden: the second click still shows the set ticked alone
  rendered.rerender(<ViewerPane {...surfaceSetsView(setsOf(VIEWS, ["pv.obj"]), onChange)} shownByDefault={[]} />);
  click(entryInput());
  expect(FakeViewerScene.latest!.visibleLayers.has("test_surfaces")).toBe(false);
  onChange.mockClear();
  click(setRows()[0].querySelector("input")!);
  expect(onChange.mock.calls).toEqual([[["church.obj", "pv.obj"], false], [["daylight.obj"], true]]);
  expect(FakeViewerScene.latest!.visibleLayers.has("test_surfaces")).toBe(true);
});

test("ticking the entry while every row is unticked shows them all", () => {
  const onChange = vi.fn();
  rendered = renderForTest(<ViewerPane {...surfaceSetsView(setsOf(VIEWS, ALL_FILES), onChange)} />);
  expect(surfacesLayer()).toBeNull();
  openLayersMenu();
  expect(layerNames()).toEqual(["Surface sets"]);                       // still listed, so the sets can be shown again
  expect(inputsChecked()).toEqual([false, false, false, false]);
  click(entryInput());
  expect(onChange).toHaveBeenCalledWith(ALL_FILES, true);
});

test("the cut clips the criterion's used part only, and the menu says grey parts are not counted", () => {
  const surfaceSets = setsOf(VIEWS);
  const view = (cut: ViewerPaneProps["testSurfacesCut"]) => <ViewerPane {...surfaceSetsView(surfaceSets)} testSurfacesCut={cut} />;
  rendered = renderForTest(view({ groupId: "1", z: 15.2 }));
  const layer = surfacesLayer()!;
  type Surfaces = THREE.Mesh<THREE.BufferGeometry, THREE.MeshLambertMaterial>;
  const [used, unused, grey] = layer.children as Surfaces[];
  expect(layer.children).toHaveLength(3);                                // a grey twin for the used part only
  expect([used.name, unused.name, grey.visible, grey.geometry === used.geometry]).toEqual(["used", "unused", true, true]);
  const kept = (mesh: Surfaces, z: number) => (mesh.material.clippingPlanes ?? []).every((plane) => plane.distanceToPoint(new THREE.Vector3(0, 0, z)) >= 0);
  expect([kept(used, 16), kept(used, 14), kept(grey, 16), kept(grey, 14)]).toEqual([true, false, false, true]);
  expect(unused.material.clippingPlanes ?? []).toEqual([]);              // the faint sets are whole
  openLayersMenu();
  expect(menuEntries()[0].querySelector<HTMLButtonElement>(".viewer-layer-info")!.title).toBe("Gray parts are not included");   // behind the (i)
  rendered.rerender(view({ groupId: "1", z: 20 }));
  expect(surfacesLayer()).toBe(layer);                                   // moved in place, not made again
  expect([kept(used, 21), kept(used, 19), kept(grey, 19)]).toEqual([true, false, true]);
  rendered.rerender(view({ groupId: "2", z: 20 }));                     // the cut of a criterion that is not in question
  expect([used.material.clippingPlanes ?? [], grey.visible]).toEqual([[], false]);
  expect(rendered.container.querySelector(".viewer-layer-info")).toBeNull();
  rendered.rerender(view(null));
  expect([used.material.clippingPlanes ?? [], grey.visible]).toEqual([[], false]);
});

test("a layer listed as missing says no result for it, and cannot be turned on", () => {
  rendered = renderForTest(<ViewerPane {...viewWithSkyDome("daylight")} missingLayers={["carved_by_criterion"]} />);
  click(rendered.container.querySelector<HTMLButtonElement>(".viewer-layers-menu > button")!);
  const entry = [...rendered.container.querySelectorAll<HTMLElement>(".viewer-layers-panel li")].find((item) => item.textContent!.includes("Removed voxels, by criterion"))!;
  expect(entry.querySelector("input")!.disabled).toBe(true);
  expect(entry.querySelector(".viewer-layer-note")!.textContent).toBe("Available when all active criteria have a result.");
});

test("a dimmed carved-by-criterion layer is drawn dimmed, and the stamp says so while it is shown", () => {
  rendered = renderForTest(<ViewerPane {...viewCarvedBy(["carved_by_criterion"])} dimmedLayers={["carved_by_criterion"]} />);
  expect(FakeViewerScene.latest!.dimmed.has("carved_by_criterion")).toBe(true);
  expect(rendered.container.querySelector(".viewer-out-of-date")).not.toBeNull();
});

// Inspect: the surface orientation layer -------------------------------------------------------------------------------------------

/** One file of two surfaces: triangles 0 and 1 are surface 0, triangle 2 is surface 1. */
const inspectFile = (overrides: Partial<InspectLayerFile> = {}): InspectLayerFile => ({
  fileName: "facades.obj",
  corners: Float32Array.from([0, 0, 0, 1, 0, 0, 1, 1, 0,   0, 0, 0, 1, 1, 0, 0, 1, 0,   5, 0, 0, 7, 0, 0, 5, 0, 2]),
  surfaceOfTriangle: Uint32Array.from([0, 0, 1]),
  surfaces: [{ centre: [0.5, 0.5, 0], normal: [0, 0, 1], area: 1 }, { centre: [5.5, 0, 0.5], normal: [0, -1, 0], area: 4 }],
  turned: new Set<number>(),
  selected: true,
  ...overrides,
});

const inspectView = (overrides: Partial<InspectView> = {}): InspectView =>
  ({ files: [inspectFile()], arrows: true, onSurfaceClick: vi.fn(), frame: null, ...overrides });

const inspectingView = (inspect: InspectView | null, extra: Partial<ViewerPaneProps> = {}): ViewerPaneProps =>
  ({ ...surfaceSetsView(setsOf(null)), inspect, ...extra });

/** What a click on triangle *triangle* of the first mesh of file *fileIndex* hits. */
function hitOn(fileIndex: number, triangle: number): THREE.Intersection {
  const mesh = FakeViewerScene.latest!.layers.get("inspect_surfaces")!.children[fileIndex].children[0];
  return { object: mesh, faceIndex: triangle, distance: 1, point: new THREE.Vector3() } as THREE.Intersection;
}

test("with inspect set the surface orientation layer is shown and the test surfaces are hidden; without it they are back", () => {
  rendered = renderForTest(<ViewerPane {...inspectingView(null)} />);
  const scene = FakeViewerScene.latest!;
  expect(scene.layersWithObjects()).toEqual(["test_surfaces"]);
  expect(scene.visibleLayers.has("test_surfaces")).toBe(true);
  rendered.rerender(<ViewerPane {...inspectingView(inspectView())} />);
  expect(scene.layersWithObjects()).toContain("inspect_surfaces");
  expect(scene.visibleLayers.has("inspect_surfaces")).toBe(true);
  expect(scene.visibleLayers.has("test_surfaces")).toBe(false);
  openLayersMenu();
  expect(menuEntries().map((item) => item.querySelector("label")!.textContent)).toEqual(["Surface orientation"]);       // no Surface sets entry, no sets
  rendered.rerender(<ViewerPane {...inspectingView(null)} />);
  expect(scene.layers.get("inspect_surfaces") ?? null).toBeNull();
  expect(scene.visibleLayers.has("test_surfaces")).toBe(true);
  expect(menuEntries().map((item) => item.querySelector("label")!.textContent)).toEqual(["Surface sets", "daylight", "church", "pv"]);
});

test("the surface orientation layer can be hidden in the layers menu, and is not hidden by the step's default layers", () => {
  rendered = renderForTest(<ViewerPane {...inspectingView(inspectView(), { shownByDefault: [] })} />);
  const scene = FakeViewerScene.latest!;
  expect(scene.visibleLayers.has("inspect_surfaces")).toBe(true);
  openLayersMenu();
  click(menuEntries()[0].querySelector("input")!);
  expect(scene.visibleLayers.has("inspect_surfaces")).toBe(false);
});

test("a click the scene reports on a surface calls onSurfaceClick with its file and surface number; a click on no surface calls nothing", () => {
  const onSurfaceClick = vi.fn();
  const files = [inspectFile(), inspectFile({ fileName: "roofs.obj", surfaceOfTriangle: Uint32Array.from([1, 1, 0]) })];
  rendered = renderForTest(<ViewerPane {...inspectingView(inspectView({ files, onSurfaceClick }))} />);
  const scene = FakeViewerScene.latest!;
  scene.clickLayer("inspect_surfaces", hitOn(0, 2));
  expect(onSurfaceClick).toHaveBeenLastCalledWith("facades.obj", 1);
  scene.clickLayer("inspect_surfaces", hitOn(1, 0));
  expect(onSurfaceClick).toHaveBeenLastCalledWith("roofs.obj", 1);
  onSurfaceClick.mockClear();
  scene.clickLayer("inspect_surfaces", { object: new THREE.Mesh(), faceIndex: 0, distance: 1, point: new THREE.Vector3() } as THREE.Intersection);
  expect(onSurfaceClick).not.toHaveBeenCalled();
});

test("a click goes to the newest onSurfaceClick, and to none once inspect is cleared", () => {
  const first = vi.fn(), second = vi.fn();
  const files = [inspectFile()];
  rendered = renderForTest(<ViewerPane {...inspectingView(inspectView({ files, onSurfaceClick: first }))} />);
  const scene = FakeViewerScene.latest!;
  rendered.rerender(<ViewerPane {...inspectingView(inspectView({ files, onSurfaceClick: second }))} />);
  scene.clickLayer("inspect_surfaces", hitOn(0, 0));
  expect(first).not.toHaveBeenCalled();
  expect(second).toHaveBeenCalledWith("facades.obj", 0);
  expect(scene.clickListenerCount("inspect_surfaces")).toBe(1);        // one listener, not one per render
  rendered.rerender(<ViewerPane {...inspectingView(null)} />);
  expect(scene.clickListenerCount("inspect_surfaces")).toBe(0);
});

test("the layer is drawn again for new files and for the arrows, and not for a new click handler", () => {
  const files = [inspectFile()];
  rendered = renderForTest(<ViewerPane {...inspectingView(inspectView({ files, arrows: false }))} />);
  const scene = FakeViewerScene.latest!;
  const first = scene.layers.get("inspect_surfaces");
  expect(first!.userData.arrowCount).toBe(0);
  rendered.rerender(<ViewerPane {...inspectingView(inspectView({ files, arrows: false, onSurfaceClick: vi.fn() }))} />);
  expect(scene.layers.get("inspect_surfaces")).toBe(first);
  rendered.rerender(<ViewerPane {...inspectingView(inspectView({ files, arrows: true }))} />);
  const withArrows = scene.layers.get("inspect_surfaces");
  expect(withArrows).not.toBe(first);
  expect(withArrows!.userData.arrowCount).toBe(2);
  rendered.rerender(<ViewerPane {...inspectingView(inspectView({ files: [inspectFile({ turned: new Set([1]) })], arrows: true }))} />);
  expect(scene.layers.get("inspect_surfaces")).not.toBe(withArrows);
});

test("a new frame request moves the camera to the box once; the same request, or none, does not", () => {
  const frame = (request: number) => ({ min: [0, 0, 0] as [number, number, number], max: [10, 5, 3] as [number, number, number], request });
  const files = [inspectFile()];
  rendered = renderForTest(<ViewerPane {...inspectingView(inspectView({ files, frame: null }))} />);
  const scene = FakeViewerScene.latest!;
  expect(scene.framedBoxes).toEqual([]);
  rendered.rerender(<ViewerPane {...inspectingView(inspectView({ files, frame: frame(1) }))} />);
  expect(scene.framedBoxes).toEqual([{ min: [0, 0, 0], max: [10, 5, 3] }]);
  rendered.rerender(<ViewerPane {...inspectingView(inspectView({ files, frame: frame(1) }))} />);
  expect(scene.framedBoxes).toHaveLength(1);
  rendered.rerender(<ViewerPane {...inspectingView(inspectView({ files, frame: frame(2) }))} />);
  expect(scene.framedBoxes).toHaveLength(2);
  rendered.rerender(<ViewerPane {...inspectingView(inspectView({ files, frame: null }))} />);
  expect(scene.framedBoxes).toHaveLength(2);
});

test("leaving Inspect after it framed a file frames the model again, so the orbit does not stay on that file; leaving without one moves nothing", () => {
  const files = [inspectFile()];
  const frame = { min: [0, 0, 0] as [number, number, number], max: [10, 5, 3] as [number, number, number], request: 1 };
  const outside = { ...inspectingView(inspectView({ files, frame: null })), inspect: null };
  rendered = renderForTest(<ViewerPane {...inspectingView(inspectView({ files, frame: null }))} />);
  const scene = FakeViewerScene.latest!;
  const frameAll = vi.spyOn(scene, "frameAll");
  rendered.rerender(<ViewerPane {...outside} />);
  expect(frameAll).not.toHaveBeenCalled();
  rendered.rerender(<ViewerPane {...inspectingView(inspectView({ files, frame }))} />);
  rendered.rerender(<ViewerPane {...outside} />);
  expect(frameAll).toHaveBeenCalledTimes(1);
  rendered.rerender(<ViewerPane {...outside} />);
  expect(frameAll).toHaveBeenCalledTimes(1);
});

test("framing leaves out what a panel covers on the left of the view: a floating panel or the step panel over a narrow window", () => {
  const rect = (left: number, right: number, top = 0, bottom = 800) => ({ left, right, top, bottom, width: right - left, height: bottom - top, x: left, y: top, toJSON() {} }) as DOMRect;
  const view = document.createElement("div"), floating = document.createElement("div"), stepPanel = document.createElement("div");
  floating.setAttribute("data-covers-view-left", "");
  stepPanel.className = "workspace-panel";
  document.body.append(view, floating, stepPanel);
  try {
    view.getBoundingClientRect = () => rect(340, 1440);
    floating.getBoundingClientRect = () => rect(352, 652);              // Studies, 12 px in from the view's left edge, 300 px wide
    stepPanel.getBoundingClientRect = () => rect(0, 340);               // docked beside the view: covers nothing
    expect(leftInsetOf(view)).toBe(312);
    floating.hidden = true;
    expect(leftInsetOf(view)).toBe(0);
    view.getBoundingClientRect = () => rect(0, 1000);                   // a narrow window: the step panel lies over the view
    expect(leftInsetOf(view)).toBe(340);
    floating.hidden = false;
    floating.getBoundingClientRect = () => rect(700, 990);              // a panel in the right half covers nothing on the left
    expect(leftInsetOf(view)).toBe(340);
  } finally {
    view.remove(); floating.remove(); stepPanel.remove();
  }
});

test("the scene asks the view how much of its left a panel covers, each time it frames", () => {
  rendered = renderForTest(<ViewerPane {...viewWithSkyDome("daylight")} />);
  const source = FakeViewerScene.latest!.leftInsetSource!;
  expect(source()).toBe(0);
  // A panel opened after the scene was made: the source measures the pane's own canvas against it when asked, not once at the start.
  const rect = (left: number, right: number) => ({ left, right, top: 0, bottom: 800, width: right - left, height: 800, x: left, y: 0, toJSON() {} }) as DOMRect;
  const canvas = rendered.container.querySelector<HTMLElement>(".viewer-canvas")!;
  const floating = document.createElement("div");
  floating.setAttribute("data-covers-view-left", "");
  document.body.append(floating);
  try {
    canvas.getBoundingClientRect = () => rect(340, 1440);
    floating.getBoundingClientRect = () => rect(352, 652);
    expect(source()).toBe(312);
    floating.hidden = true;
    expect(source()).toBe(0);
  } finally {
    floating.remove();
  }
});

test("the line under the skipped surfaces counts them by reason", () => {
  const surface = (reason: "non-planar" | "no samples" | "overlapping") => ({ reason, vertices: [] });
  expect(skippedSurfacesLine({ surface_count: 43, surfaces: [surface("non-planar"), surface("non-planar"), surface("no samples"), surface("overlapping")] }))
    .toBe("4 of 43 surfaces not protected: 2 not flat, 1 without test points, 1 with overlapping triangles.");
});

test("the skipped surfaces are drawn in the local origin, with their count by reason in the layers menu", () => {
  const skippedSurfaces = { surface_count: 4, surfaces: [{ reason: "non-planar" as const, vertices: [[10, 20, 0], [11, 20, 0], [10, 21, 3]] }] };
  rendered = renderForTest(<ViewerPane {...viewWithSkyDome("daylight")} shownByDefault={["skipped_surfaces"]} localOrigin={[10, 20, 0]}
                                       results={{ ...NO_VIEWER_RESULTS, skippedSurfaces }} />);
  const layer = FakeViewerScene.latest!.layers.get("skipped_surfaces") as THREE.Mesh<THREE.BufferGeometry>;
  expect([...layer.geometry.getAttribute("position").array]).toEqual([0, 0, 0, 1, 0, 0, 0, 1, 3]);
  expect(FakeViewerScene.latest!.visibleLayers.has("skipped_surfaces")).toBe(true);
  click(rendered.container.querySelector<HTMLButtonElement>(".viewer-layers-menu > button")!);
  expect(layerRow("Skipped test surfaces").querySelector<HTMLElement>(".viewer-layer-info")!.title).toBe("1 of 4 surfaces not protected: 1 not flat.");
});

test("the removed voxels are drawn apart from the kept ones, and shown once ticked", () => {
  const scorePoints: ScorePoints = {
    ...VIEW_SCORE_POINTS, header: { ...VIEW_SCORE_POINTS.header, shape: [3, 1, 1], occupied_count: 3, point_count: 3 }, indices: Uint32Array.from([0, 1, 2]),
    scores: Float32Array.from([0.5, 20, 30]), kept: Uint8Array.from([1, 0, 0]), comparedScores: Float32Array.from([5, 20, 30]),
  };
  rendered = renderForTest(<ViewerPane {...viewWithSkyDome("view")} shownByDefault={["kept_voxels"]} results={{ ...NO_VIEWER_RESULTS, scorePoints,
    carving: { ...VIEW_CARVING, voxels_occupied: 3, voxels_removed: 2 } }} />);
  const scene = FakeViewerScene.latest!;
  expect((scene.layers.get("kept_voxels") as THREE.InstancedMesh).count).toBe(1);
  expect(scene.layers.get("carved_voxels")).not.toBeNull();
  expect(scene.visibleLayers.has("carved_voxels")).toBe(false);
  click(rendered.container.querySelector<HTMLButtonElement>(".viewer-layers-menu > button")!);
  click(layerRow("Removed voxels").querySelector("input")!);
  expect(scene.visibleLayers.has("carved_voxels")).toBe(true);
});

test("the voxels are not built again for a new array with the same local origin", () => {
  const view = (localOrigin: [number, number, number]) => <ViewerPane {...viewWithSkyDome("view")} shownByDefault={["kept_voxels"]} localOrigin={localOrigin}
                                                                      results={VIEW_RESULTS} />;
  rendered = renderForTest(view([1, 2, 0]));
  const builds = () => FakeViewerScene.latest!.layerSets.get("kept_voxels");
  const before = builds();
  rendered.rerender(view([1, 2, 0]));
  expect(builds()).toBe(before);
  rendered.rerender(view([3, 2, 0]));
  expect(builds()).toBe(before! + 1);
});

// The view features' band ---------------------------------------------------------

const SEA = { id: 1, name: "Sea", colour: "#3d85c6", squares: [[100, 13]] as [number, number][] };
const BAND = { eye: [0, 0, 50] as [number, number, number], radius: 100, groundZ: 0, bottomDeg: -30 };
/** A ray from the eye along the sight line at *bearing* and *altitude* (degrees): it leaves the band on that square. */
function rayToBand(bearing: number, altitude: number) {
  const azimuth = (bearing * Math.PI) / 180;
  return { origin: BAND.eye, direction: [Math.sin(azimuth), Math.cos(azimuth), Math.tan((altitude * Math.PI) / 180)] as [number, number, number] };
}

function viewWithBand(mode: string, features = [SEA]): ViewerPaneProps {
  return { ...viewWithSkyDome(mode), results: NO_VIEWER_RESULTS, shownByDefault: [], viewBand: { features, band: BAND } };
}

test("the sun's panel lies in the tool column", () => {
  const tools = (sunOpen: boolean): ViewerPaneProps => ({
    ...viewWithBand("view"),
    sunTool: { open: sunOpen, onToggle: () => {}, panel: <p className="test-sun-panel">sun</p> },
  });
  rendered = renderForTest(<ViewerPane {...tools(false)} />);
  expect(rendered.container.querySelector(".viewer-tool-panels")).toBeNull();
  rendered.rerender(<ViewerPane {...tools(true)} />);
  const column = rendered.container.querySelector(".viewer-tool-panels")!;
  expect([...column.children].map((child) => child.className)).toEqual(["test-sun-panel"]);
});

// --- The toolbar's Backdrop

const openBackdrop = () => click(rendered!.container.querySelector<HTMLButtonElement>(".viewer-backdrop-button")!);
/** The row of the Backdrop panel named *name*. */
const backdropRow = (name: string) => [...rendered!.container.querySelectorAll<HTMLLIElement>(".viewer-backdrop-panel li")]
  .find((row) => row.querySelector(".viewer-layer-name")?.textContent === name)!;
const backdropBox = (name: string) => backdropRow(name).querySelector<HTMLInputElement>("input[type='checkbox']")!;

test("the toolbar's Backdrop holds the base image, the sky dome and the distant features, which the Layers menu no longer lists", () => {
  rendered = renderForTest(<ViewerPane {...viewWithSkyDome("daylight")} viewBand={{ features: [SEA], band: BAND }} />);
  const toolbarButtons = [...rendered.container.querySelectorAll(".viewer-toolbar button")].map((button) => button.getAttribute("aria-label"));
  expect(toolbarButtons).toContain("Backdrop");
  expect(toolbarButtons).not.toContain("Distant features");
  expect(toolbarButtons).not.toContain("Base image");
  // they were its only layers: the Layers menu has nothing to list and is not shown
  expect(rendered.container.querySelector(".viewer-right-column .viewer-layers-menu")).toBeNull();
  openBackdrop();
  expect([backdropBox("Sky dome").checked, backdropBox("Distant features").checked]).toEqual([true, true]);
  expect(backdropBox("Base image").disabled).toBe(true);
  expect(backdropRow("Base image").textContent).toContain("Add a base image in Inputs, under Base image.");
  click(backdropBox("Sky dome"));
  expect(FakeViewerScene.latest!.visibleLayers.has("sky_dome")).toBe(false);
  click(backdropBox("Distant features"));
  expect(FakeViewerScene.latest!.visibleLayers.has("view_features")).toBe(false);
});

test("Backdrop's transparency sliders set the base image's opacity and the sky dome's", () => {
  const onBaseImageOpacityChange = vi.fn();
  rendered = renderForTest(<ViewerPane {...viewWithSkyDome("daylight")} baseImage={new THREE.Mesh()} baseImageOpacity={0.8}
                                       onBaseImageOpacityChange={onBaseImageOpacityChange} />);
  openBackdrop();
  const slider = (name: string) => backdropRow(name).querySelector<HTMLInputElement>("input[type='range']")!;
  expect(slider("Base image").value).toBe("20");
  type(slider("Base image"), "35");
  expect(onBaseImageOpacityChange).toHaveBeenCalledWith(0.65);
  type(slider("Sky dome"), "50");
  expect(FakeViewerScene.latest!.skyDomeOpacity).toBe(0.5);
});

test("without a sky dome its row says there is none in this view; without squares the distant features' row says there are none", () => {
  rendered = renderForTest(<ViewerPane {...viewWithBand("daylight", [])} />);
  openBackdrop();
  expect(backdropBox("Sky dome").disabled).toBe(true);
  expect(backdropRow("Sky dome").textContent).toContain("No sky dome in this view.");
  expect(backdropBox("Distant features").disabled).toBe(true);
  expect(backdropRow("Distant features").textContent).toContain("No distant features yet. Draw them in Inputs, under Distant features.");
});

test("with painted features but no band to draw, the distant features' row gives the reason it is told, not that none are painted", () => {
  rendered = renderForTest(<ViewerPane {...viewWithBand("daylight", [])} viewBandNote="The distant features are drawn around the maximum volume. Add one in Inputs, under Site." />);
  openBackdrop();
  expect(backdropBox("Distant features").disabled).toBe(true);
  expect(backdropRow("Distant features").textContent).toContain("drawn around the maximum volume");
  expect(backdropRow("Distant features").textContent).not.toContain("No painted distant features yet");
});

test("with no band but one to ask for, Backdrop's Distant features row starts unticked, and ticking it asks for the band and shows it", () => {
  const requestViewBand = vi.fn();
  rendered = renderForTest(<ViewerPane {...viewWithSkyDome("daylight")} requestViewBand={requestViewBand} />);
  expect(FakeViewerScene.latest!.layersWithObjects()).not.toContain("view_features");
  openBackdrop();
  expect([backdropBox("Distant features").disabled, backdropBox("Distant features").checked]).toEqual([false, false]);
  expect(backdropRow("Distant features").textContent).not.toContain("No painted distant features yet");
  click(backdropBox("Distant features"));
  expect(requestViewBand).toHaveBeenCalledTimes(1);
  rendered.rerender(<ViewerPane {...viewWithSkyDome("daylight")} requestViewBand={requestViewBand} viewBand={{ features: [SEA], band: BAND, startsHidden: true }} />);
  expect(FakeViewerScene.latest!.visibleLayers.has("view_features")).toBe(true);
  expect(backdropBox("Distant features").checked).toBe(true);
});

test("a Distant features tick made while a band was drawn does not show as ticked where the band is only on request", () => {
  const requestViewBand = vi.fn();
  rendered = renderForTest(<ViewerPane {...viewWithBand("view")} />);
  openBackdrop();
  click(backdropBox("Distant features"));                                                // hidden, then shown again: the choice is now "shown"
  click(backdropBox("Distant features"));
  expect(backdropBox("Distant features").checked).toBe(true);
  rendered.rerender(<ViewerPane {...viewWithBand("view")} viewBand={null} requestViewBand={requestViewBand} />);   // another criterion: no band until asked for
  expect(FakeViewerScene.latest!.layersWithObjects()).not.toContain("view_features");
  expect([backdropBox("Distant features").disabled, backdropBox("Distant features").checked]).toEqual([false, false]);
  click(backdropBox("Distant features"));
  expect(requestViewBand).toHaveBeenCalledTimes(1);
});

test("the band layer is set whenever the band has squares, whatever the mode, listed in Backdrop with its note, and not set without squares", () => {
  rendered = renderForTest(<ViewerPane {...viewWithBand("view")} />);
  expect(FakeViewerScene.latest!.layersWithObjects()).toEqual(["view_features"]);
  expect(FakeViewerScene.latest!.visibleLayers.has("view_features")).toBe(true);
  const band = FakeViewerScene.latest!.layers.get("view_features")!;
  expect(band.children.map((child) => child.name)).toEqual(["view_feature_1"]);          // the main view: the features alone, no lines, no grey picture
  expect(layerHooks(band).setPointer).toBeUndefined();
  openBackdrop();
  expect(backdropBox("Distant features").disabled).toBe(false);
  expect(backdropRow("Distant features").querySelector<HTMLButtonElement>(".viewer-layer-info")!.title)
    .toBe("The band shows the direction of each feature, not its position in the model.");
  rendered.rerender(<ViewerPane {...viewWithBand("daylight")} />);                        // the band is drawn whenever it has squares: the workspace decides
  expect(FakeViewerScene.latest!.layersWithObjects()).toEqual(["view_features"]);
  expect(backdropBox("Distant features").disabled).toBe(false);
  rendered.rerender(<ViewerPane {...viewWithBand("daylight", [])} />);
  expect(FakeViewerScene.latest!.layersWithObjects()).toEqual([]);
  rendered.rerender(<ViewerPane {...viewWithBand("view", [{ ...SEA, squares: [] }])} />);
  expect(FakeViewerScene.latest!.layersWithObjects()).toEqual([]);
});

test("Backdrop switches the band off", () => {
  rendered = renderForTest(<ViewerPane {...viewWithBand("view")} />);
  openBackdrop();
  click(backdropBox("Distant features"));
  expect(FakeViewerScene.latest!.visibleLayers.has("view_features")).toBe(false);
});

test("a band that starts hidden is listed switched off, and Backdrop switches it on", () => {
  rendered = renderForTest(<ViewerPane {...viewWithBand("daylight")} viewBand={{ features: [SEA], band: BAND, startsHidden: true }} />);
  expect(FakeViewerScene.latest!.layersWithObjects()).toEqual(["view_features"]);
  expect(FakeViewerScene.latest!.visibleLayers.has("view_features")).toBe(false);
  openBackdrop();
  const bandSwitch = backdropBox("Distant features");
  expect(bandSwitch.checked).toBe(false);
  click(bandSwitch);
  expect(FakeViewerScene.latest!.visibleLayers.has("view_features")).toBe(true);
});

test("the active feature given to the pane is drawn stronger", () => {
  rendered = renderForTest(<ViewerPane {...viewWithBand("view", [SEA, { id: 2, name: "Hills", colour: "#81b29a", squares: [[5, 20]] }])} />);
  const opacities = () => (FakeViewerScene.latest!.layers.get("view_features") as THREE.Group).children.filter((child) => (child as THREE.Mesh).isMesh).map((child) => ((child as THREE.Mesh).material as THREE.Material).opacity);
  const [seaPlain, hillsPlain] = opacities();
  expect(seaPlain).toBe(hillsPlain);
  rendered.rerender(<ViewerPane {...viewWithBand("view", [SEA, { id: 2, name: "Hills", colour: "#81b29a", squares: [[5, 20]] }])}
                                viewBand={{ features: [SEA, { id: 2, name: "Hills", colour: "#81b29a", squares: [[5, 20]] }], band: BAND, activeId: 2 }} />);
  const [seaNow, hillsNow] = opacities();
  expect(hillsNow).toBeGreaterThan(seaNow);
});

const MOUNTAIN = { id: 2, name: "Mountain", colour: "#81b29a", squares: [[5, 20]] as [number, number][] };

test("the project's features the criterion does not keep in view are drawn too, at about a third of the strength, and say so at the pointer", () => {
  rendered = renderForTest(<ViewerPane {...viewWithBand("view")} viewBand={{ features: [SEA], unpicked: [MOUNTAIN], band: BAND }} />);
  const meshes = (FakeViewerScene.latest!.layers.get("view_features") as THREE.Group).children.filter((child): child is THREE.Mesh => child instanceof THREE.Mesh);
  expect(meshes.map((mesh) => mesh.name)).toEqual(["view_feature_1", "view_feature_2"]);
  const [sea, mountain] = meshes.map((mesh) => (mesh.material as THREE.Material).opacity);
  expect(mountain).toBeCloseTo(sea / 3, 6);
  const scene = FakeViewerScene.latest!;
  act(() => scene.sendPointerRay(rayToBand(11, 11)));
  expect(scene.pointerText).toBe("Mountain: not used by this criterion");
  act(() => scene.sendPointerRay(rayToBand(201, -3)));
  expect(scene.pointerText).toBe("Sea, bearing 200 to 202, altitude -4 to -2");
});

test("on a band of obstacles the fainter features say at the pointer that they do not block sun and sky", () => {
  rendered = renderForTest(<ViewerPane {...viewWithBand("daylight")} viewBand={{ features: [SEA], unpicked: [MOUNTAIN], band: BAND, ofObstacles: true }} />);
  const scene = FakeViewerScene.latest!;
  act(() => scene.sendPointerRay(rayToBand(11, 11)));
  expect(scene.pointerText).toBe("Mountain: does not block sun and sky");
  act(() => scene.sendPointerRay(rayToBand(201, -3)));
  expect(scene.pointerText).toBe("Sea, bearing 200 to 202, altitude -4 to -2");
});

test("the band is listed when only a feature the criterion does not keep in view has squares", () => {
  rendered = renderForTest(<ViewerPane {...viewWithBand("view")} viewBand={{ features: [{ ...SEA, squares: [] }], unpicked: [MOUNTAIN], band: BAND }} />);
  expect(FakeViewerScene.latest!.layersWithObjects()).toEqual(["view_features"]);
  expect((FakeViewerScene.latest!.layers.get("view_features") as THREE.Group).children.map((child) => child.name)).toEqual(["view_feature_2"]);
  rendered.rerender(<ViewerPane {...viewWithBand("view")} viewBand={{ features: [{ ...SEA, squares: [] }], unpicked: [{ ...MOUNTAIN, squares: [] }], band: BAND }} />);
  expect(FakeViewerScene.latest!.layersWithObjects()).toEqual([]);
});

test("pointing at a painted square names its feature with its bearings and altitudes; an unpainted square and the end of the pointer show nothing", () => {
  rendered = renderForTest(<ViewerPane {...viewWithBand("view")} />);
  const scene = FakeViewerScene.latest!;
  act(() => scene.sendPointerRay(rayToBand(201, -3)));
  expect(scene.pointerText).toBe("Sea, bearing 200 to 202, altitude -4 to -2");
  act(() => scene.sendPointerRay(rayToBand(10, -3)));
  expect(scene.pointerText).toBeNull();
  // From outside the band, level, through its near side and its axis: the square of the far wall, where the ray leaves the cylinder
  const farWall: [number, number, number] = [100 * Math.sin((201 * Math.PI) / 180), 100 * Math.cos((201 * Math.PI) / 180), 50 + 100 * Math.tan((-3 * Math.PI) / 180)];
  act(() => scene.sendPointerRay({ origin: [-3 * farWall[0], -3 * farWall[1], farWall[2]], direction: [4 * farWall[0], 4 * farWall[1], 0] }));
  expect(scene.pointerText).toBe("Sea, bearing 200 to 202, altitude -4 to -2");
  act(() => scene.sendPointerRay(rayToBand(201, -3)));
  act(() => scene.sendPointerRay(null));
  expect(scene.pointerText).toBeNull();
});

test("the pointer text is cleared when the features change or the layer is hidden while the pointer is still, and the listener goes with the pane", () => {
  rendered = renderForTest(<ViewerPane {...viewWithBand("view")} />);
  const scene = FakeViewerScene.latest!;
  const ray = rayToBand(201, -3);
  act(() => scene.sendPointerRay(ray));
  expect(scene.pointerText).toBe("Sea, bearing 200 to 202, altitude -4 to -2");
  rendered.rerender(<ViewerPane {...viewWithBand("view", [{ ...SEA, name: "Ocean" }])} />);
  expect(scene.pointerText).toBeNull();
  act(() => scene.sendPointerRay(ray));
  expect(scene.pointerText).toBe("Ocean, bearing 200 to 202, altitude -4 to -2");
  openBackdrop();
  click(backdropBox("Distant features"));
  expect(scene.pointerText).toBeNull();
  expect(scene.pointerRayListenerCount()).toBe(0);
  click(backdropBox("Distant features"));
  expect(scene.pointerRayListenerCount()).toBe(1);
  rendered.unmount();
  rendered = null;
  expect(scene.pointerRayListenerCount()).toBe(0);
});

// What is still seen ----------------------------------------------

const RUN_SEA = { id: 1, name: "Sea", colour: "#3d85c6", squares: [[100, 13], [101, 13]] as [number, number][] };
const STILL_SEEN = { runFeatures: [RUN_SEA], shades: new Map<string, number | null>([["100,13", 0.8], ["101,13", null]]) };
const NBSP = "\u00a0";

function viewWithStillSeen(features = [SEA]): ViewerPaneProps {
  return { ...viewWithBand("view", features), viewBand: { features, band: BAND, ...STILL_SEEN } };
}
const shadingButtons = () => [...rendered!.container.querySelectorAll<HTMLButtonElement>(".viewer-band-shading button")];
const bandMeshes = () => (FakeViewerScene.latest!.layers.get("view_features") as THREE.Group).children.filter((child): child is THREE.Mesh => child instanceof THREE.Mesh);
const legendText = () => rendered!.container.querySelector(".viewer-legend")?.textContent ?? "";

test("the switch Features | Still seen is on the band's row of Backdrop only with the run's result, and starts on Features", () => {
  rendered = renderForTest(<ViewerPane {...viewWithBand("view")} />);
  openBackdrop();
  expect(shadingButtons()).toHaveLength(0);
  rendered.rerender(<ViewerPane {...viewWithStillSeen()} />);
  expect(shadingButtons().map((button) => [button.textContent, button.getAttribute("aria-pressed")])).toEqual([["Features", "true"], ["View remaining", "false"]]);
  expect(shadingButtons()[0].closest("li")!.textContent).toContain("Distant features");
  expect(legendText()).not.toContain("View remaining");
});

test("under Still seen the band draws the run's squares on the ramp with the legend View still seen from 0 % to 100 %; the choice stays across steps", () => {
  rendered = renderForTest(<ViewerPane {...viewWithStillSeen([{ ...SEA, squares: [[50, 20]] }])} />);
  expect(bandMeshes().map((mesh) => mesh.name)).toEqual(["view_feature_1"]);        // the feature's squares as they are now, plain
  openBackdrop();
  click(shadingButtons()[1]);
  expect(shadingButtons()[1].getAttribute("aria-pressed")).toBe("true");
  const [seen, unseen] = bandMeshes();
  expect(seen.geometry.getAttribute("position").count / 6).toBe(1);                // the run's squares: (100, 13) shaded,
  const colours = seen.geometry.getAttribute("color");
  expect(new THREE.Color(colours.getX(0), colours.getY(0), colours.getZ(0)).getHexString()).toBe(new THREE.Color(cividis(0.8)).getHexString());
  expect(unseen.name).toBe("view_unseen_squares");                                   // and (101, 13), seen by no test point, faint
  expect(legendText()).toContain("View remaining");
  expect(legendText()).toContain(`0${NBSP}%`);
  expect(legendText()).toContain(`100${NBSP}%`);
  rendered.rerender(<ViewerPane {...viewWithStillSeen([{ ...SEA, squares: [[50, 20]] }])} shownByDefault={["sky_dome"]} />);
  expect(shadingButtons()[1].getAttribute("aria-pressed")).toBe("true");
  click(shadingButtons()[0]);
  expect(legendText()).not.toContain("View remaining");
  expect(bandMeshes().map((mesh) => mesh.geometry.getAttribute("position").count / 6)).toEqual([1]);
});

test("under Still seen the band draws the run's squares only, not the features the criterion does not keep in view", () => {
  rendered = renderForTest(<ViewerPane {...viewWithStillSeen()} viewBand={{ features: [SEA], unpicked: [MOUNTAIN], band: BAND, ...STILL_SEEN }} />);
  openBackdrop();
  click(shadingButtons()[1]);
  expect(bandMeshes().map((mesh) => mesh.name)).toEqual(["view_feature_1", "view_unseen_squares"]);
  const scene = FakeViewerScene.latest!;
  act(() => scene.sendPointerRay(rayToBand(11, 11)));
  expect(scene.pointerText).toBeNull();
});

test("under Still seen pointing at a square says how much of it is still seen, or that no test point sees that direction", () => {
  rendered = renderForTest(<ViewerPane {...viewWithStillSeen()} />);
  const scene = FakeViewerScene.latest!;
  openBackdrop();
  click(shadingButtons()[1]);
  act(() => scene.sendPointerRay(rayToBand(201, -3)));
  expect(scene.pointerText).toBe(`Sea: 80${NBSP}% of the view across the empty site remains`);
  act(() => scene.sendPointerRay(rayToBand(203, -3)));
  expect(scene.pointerText).toBe("Not visible from any test point, even on an empty site");
  click(shadingButtons()[0]);
  expect(scene.pointerText).toBeNull();
  act(() => scene.sendPointerRay(rayToBand(201, -3)));
  expect(scene.pointerText).toBe("Sea, bearing 200 to 202, altitude -4 to -2");
});

test("the shaded band is dimmed with the criterion's other results when they are out of date; the plain band is not", () => {
  rendered = renderForTest(<ViewerPane {...viewWithStillSeen()} dimmedLayers={["view_features"]} />);
  const stamp = () => rendered!.container.querySelector(".viewer-out-of-date");
  expect(FakeViewerScene.latest!.dimmed.has("view_features")).toBe(false);
  expect(stamp()).toBeNull();
  openBackdrop();
  click(shadingButtons()[1]);
  expect(FakeViewerScene.latest!.dimmed.has("view_features")).toBe(true);
  expect(stamp()).not.toBeNull();
});

test("with Still seen on, a run without squares leaves the band's row and its switch, so Features can be chosen again", () => {
  rendered = renderForTest(<ViewerPane {...viewWithStillSeen()} />);
  openBackdrop();
  click(shadingButtons()[1]);
  rendered.rerender(<ViewerPane {...viewWithBand("view")} viewBand={{ features: [SEA], band: BAND, runFeatures: [{ ...RUN_SEA, squares: [] }], shades: new Map() }} />);
  expect(FakeViewerScene.latest!.layersWithObjects()).toEqual([]);                 // nothing of the run to draw
  expect(shadingButtons()[1].getAttribute("aria-pressed")).toBe("true");
  click(shadingButtons()[0]);
  expect(FakeViewerScene.latest!.layersWithObjects()).toEqual(["view_features"]);
});

test("the choice of Still seen is kept per criterion: another criterion starts on Features, and coming back finds it as left", () => {
  const ofCriterion = (criterionId: string) => <ViewerPane {...viewWithBand("view")} viewBand={{ features: [SEA], band: BAND, ...STILL_SEEN, criterionId }} />;
  rendered = renderForTest(ofCriterion("1"));
  openBackdrop();
  click(shadingButtons()[1]);
  rendered.rerender(ofCriterion("2"));
  expect(shadingButtons()[0].getAttribute("aria-pressed")).toBe("true");
  rendered.rerender(ofCriterion("1"));
  expect(shadingButtons()[1].getAttribute("aria-pressed")).toBe("true");
});

// Painting the view features: the pane's painting, as the editor gives it
const SUN_PATH = { path: { days: [{ date: "12-21", day_path: [[1, 0, 0.1], [0, -1, 0.4], [-1, 0, 0.1]], period_path: [[0.3, -1, 0.4], [-0.3, -1, 0.4]],
                                    markers: [{ hour: 12, vector: [0, -1, 0.45] }] }] }, northDegrees: 0 } as unknown as NonNullable<ViewerPaneProps["sunPath"]>;
function painting(changes: Partial<BandPainting> = {}): ViewPainting {
  const band: BandPainting = { band: BAND, north: 0, eye: BAND.eye, features: [SEA], activeId: 1, tool: "look", draft: null, onDraft: () => {}, onStroke: () => {},
                               skyline: true, fade: false, eyeAboveGroundM: 50, onPointer: () => {}, ...changes };
  return { fade: band.fade, painter: (scene, sources, onBand) => <BandPainter scene={scene} painting={band} skylineSources={sources} onBand={onBand} /> };
}
/** The 2D canvas the sun path's discs and labels draw on (jsdom has none). */
function drawableCanvas() {
  const drawing = { font: "", fillStyle: "", textBaseline: "", measureText: () => ({ width: 40 }), fillText() {}, beginPath() {}, arc() {}, fill() {} };
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(((kind: string) => (kind === "2d" ? drawing : kind === "webgl2" ? {} : null)) as never);
}
const WITH_SKY_DOME = { ...NO_VIEWER_RESULTS, skyDome: SKY_DOME };
function viewWhilePainting(mode: string, changes: Partial<ViewerPaneProps> = {}): ViewerPaneProps {
  return { ...viewWithSkyDome(mode), sunPath: SUN_PATH, shownByDefault: ["sky_dome", "sun_path", "context"], context: new THREE.BoxGeometry(1, 1, 1),
           terrain: new THREE.BoxGeometry(10, 10, 1), ...changes };
}
const layerRow = (name: string) => [...rendered!.container.querySelectorAll(".viewer-layers-panel > li")].find((row) => row.querySelector("label")!.textContent === name)!;

test("while painting, the band is drawn in any mode, its row locked, and the sky dome and sun path hidden with a note", () => {
  drawableCanvas();
  rendered = renderForTest(<ViewerPane {...viewWhilePainting("time-based")} painting={painting()} />);
  const scene = FakeViewerScene.latest!;
  const band = scene.layers.get("view_features")!;
  expect(band.children.some((child) => child.name === "band_grid")).toBe(true);         // the painting band, with its grid
  expect(scene.visibleLayers.has("view_features")).toBe(true);
  expect(scene.visibleLayers.has("sky_dome")).toBe(false);
  expect(scene.visibleLayers.has("sun_path")).toBe(false);
  openLayersMenu();
  const sunPathRow = layerRow("Sun path");
  expect([sunPathRow.querySelector("input")!.disabled, sunPathRow.querySelector("input")!.checked]).toEqual([true, false]);
  expect(sunPathRow.textContent).toContain("Hidden while you draw distant features");
  openBackdrop();
  expect([backdropBox("Sky dome").disabled, backdropBox("Sky dome").checked]).toEqual([true, false]);
  expect(backdropRow("Sky dome").textContent).toContain("Hidden while you draw distant features");
  expect([backdropBox("Distant features").disabled, backdropBox("Distant features").checked]).toEqual([true, true]);
});

test("closing the painting brings back every row as it was: a band hidden before stays hidden, the sky dome's remembered choice untouched", () => {
  drawableCanvas();
  rendered = renderForTest(<ViewerPane {...viewWithBand("view")} sunPath={SUN_PATH} shownByDefault={["sky_dome", "sun_path"]} results={WITH_SKY_DOME} />);
  const scene = FakeViewerScene.latest!;
  openBackdrop();
  click(backdropBox("Distant features"));
  expect(scene.visibleLayers.has("view_features")).toBe(false);
  rendered.rerender(<ViewerPane {...viewWithBand("view")} sunPath={SUN_PATH} shownByDefault={["sky_dome", "sun_path"]} results={WITH_SKY_DOME} painting={painting()} />);
  expect(scene.visibleLayers.has("view_features")).toBe(true);
  expect(scene.visibleLayers.has("sky_dome")).toBe(false);
  rendered.rerender(<ViewerPane {...viewWithBand("view")} sunPath={SUN_PATH} shownByDefault={["sky_dome", "sun_path"]} results={WITH_SKY_DOME} painting={null} />);
  expect(scene.visibleLayers.has("view_features")).toBe(false);
  expect(scene.layers.get("view_features")!.children.some((child) => child.name === "band_grid")).toBe(false);   // the band of results again
  expect(scene.visibleLayers.has("sky_dome")).toBe(true);
  expect(scene.visibleLayers.has("sun_path")).toBe(true);
  expect(window.localStorage.getItem("usc.skyDomeHidden")).toBeNull();
});

test("Fade context dims the context and the terrain, not the base image", () => {
  drawableCanvas();
  const plane = new THREE.Mesh();
  rendered = renderForTest(<ViewerPane {...viewWhilePainting("view")} baseImage={plane} painting={painting()} />);
  const scene = FakeViewerScene.latest!;
  expect([...scene.dimmed]).toEqual([]);
  rendered.rerender(<ViewerPane {...viewWhilePainting("view")} baseImage={plane} painting={painting({ fade: true })} />);
  expect([...scene.dimmed].sort()).toEqual(["context", "terrain"]);
  rendered.rerender(<ViewerPane {...viewWhilePainting("view")} baseImage={plane} painting={null} />);
  expect([...scene.dimmed]).toEqual([]);
});

test("a carved criterion shows the features, not Still seen, while painting, and Still seen again after", () => {
  rendered = renderForTest(<ViewerPane {...viewWithStillSeen()} />);
  openBackdrop();
  click(shadingButtons()[1]);
  expect(legendText()).toContain("View remaining");
  rendered.rerender(<ViewerPane {...viewWithStillSeen()} painting={painting()} />);
  expect(legendText()).not.toContain("View remaining");
  expect(shadingButtons()).toHaveLength(0);
  rendered.rerender(<ViewerPane {...viewWithStillSeen()} painting={null} />);
  expect(legendText()).toContain("View remaining");
});

test("while painting, the text at the pointer is the painting's, not the band of results' label", () => {
  rendered = renderForTest(<ViewerPane {...viewWithBand("view")} painting={painting()} />);
  const scene = FakeViewerScene.latest!;
  act(() => scene.sendPointerRay(rayToBand(201, -3)));
  expect(scene.pointerText).toMatch(/^Bearing 200 to 202, altitude -4 to -2: Sea\./);
});

test("while painting, the grey picture is drawn from the maximum volume, the context and the terrain the view has now, and again for a new context", () => {
  drawableCanvas();
  rendered = renderForTest(<ViewerPane {...viewWhilePainting("view")} painting={painting()} />);
  const scene = FakeViewerScene.latest!;
  const drawnFrom = () => scene.skylines.at(-1)!.objects;
  expect(drawnFrom()).toEqual([scene.layers.get("max_volume"), scene.layers.get("context"), scene.layers.get("terrain")].filter(Boolean));
  expect(drawnFrom()).toContain(scene.layers.get("context"));
  rendered.rerender(<ViewerPane {...viewWhilePainting("view", { context: new THREE.BoxGeometry(2, 2, 2) })} painting={painting()} />);
  expect(drawnFrom()).toContain(scene.layers.get("context"));
});

test("while painting in Inspect, a click on a surface is not taken as a click on it; it is again once painting ends", () => {
  const onSurfaceClick = vi.fn();
  rendered = renderForTest(<ViewerPane {...inspectingView(inspectView({ onSurfaceClick }))} painting={painting()} />);
  const scene = FakeViewerScene.latest!;
  scene.clickLayer("inspect_surfaces", hitOn(0, 0));
  expect(onSurfaceClick).not.toHaveBeenCalled();
  rendered.rerender(<ViewerPane {...inspectingView(inspectView({ onSurfaceClick }))} painting={null} />);
  scene.clickLayer("inspect_surfaces", hitOn(0, 0));
  expect(onSurfaceClick).toHaveBeenCalledTimes(1);
});

test("the layers menu and the legend share the right-hand column of the view, the menu over the legend", () => {
  drawableCanvas();
  rendered = renderForTest(<ViewerPane {...viewWhilePainting("view")} />);
  const column = rendered.container.querySelector(".viewer-pane > .viewer-right-column")!;
  expect([...column.children].map((child) => child.classList.contains("viewer-layers-menu") ? "menu" : child.classList.contains("viewer-legend") ? "legend" : "other"))
    .toEqual(["menu", "legend"]);
});

// The targets of a Views criterion -------

const targetWall = () => new THREE.PlaneGeometry(10, 4).rotateX(Math.PI / 2);        // in the plane y = 0, 10 m wide
const CHURCH = () => ({ name: "Church", file: "church.obj", colour: "#4477aa", geometry: targetWall() });
const unitPatch = (x: number) => [[x, 0, 0], [x + 1, 0, 0], [x + 1, 0, 1], [x, 0, 1]];
const CHURCH_SHADES = [{ name: "Church", file: "church.obj", quads: [unitPatch(0), unitPatch(1)], shares: [0.8, null] }];
const towardsTheWall = (x: number) => ({ origin: [x, -5, 0.5] as [number, number, number], direction: [0, 1, 0] as [number, number, number] });

function viewWithTargets(viewTargets: ViewerPaneProps["viewTargets"]): ViewerPaneProps {
  return { ...surfaceSetsView(setsOf(VIEWS)), mode: "view", viewTargets };
}
const targetsLayer = () => FakeViewerScene.latest!.layers.get("view_targets") as THREE.Group;

test("view targets follow the Surface sets tick; the switch Targets | Still seen sits under Surface sets, kept per criterion", () => {
  const ofCriterion = (criterionId: string, shades?: typeof CHURCH_SHADES) => <ViewerPane {...viewWithTargets({ parts: [CHURCH()], criterionId, shades })} />;
  rendered = renderForTest(ofCriterion("1"));
  const scene = FakeViewerScene.latest!;
  expect(scene.visibleLayers.has("view_targets")).toBe(true);
  expect(targetsLayer().children.some((child) => child instanceof THREE.LineSegments)).toBe(true);
  openLayersMenu();
  expect(layerNames()).toEqual(["Surface sets"]);                          // no View targets entry: the target is a set
  expect(shadingButtons()).toHaveLength(0);                                 // no switch before a run
  click(entryInput());
  expect(scene.visibleLayers.has("view_targets")).toBe(false);
  click(entryInput());
  expect(scene.visibleLayers.has("view_targets")).toBe(true);
  rendered.rerender(ofCriterion("1", CHURCH_SHADES));
  expect(shadingButtons().map((button) => [button.textContent, button.getAttribute("aria-pressed")])).toEqual([["Targets", "true"], ["View remaining", "false"]]);
  expect(shadingButtons()[0].closest("li")!.querySelector("label")!.textContent).toBe("Surface sets");
  expect(targetsLayer().children.some((child) => child instanceof THREE.LineSegments)).toBe(true);
  expect(legendText()).not.toContain("View remaining");
  click(shadingButtons()[1]);
  rendered.rerender(ofCriterion("2", CHURCH_SHADES));
  expect(shadingButtons()[0].getAttribute("aria-pressed")).toBe("true");
  rendered.rerender(ofCriterion("1", CHURCH_SHADES));
  expect(shadingButtons()[1].getAttribute("aria-pressed")).toBe("true");
});

test("before a run pointing at a target names it; with the Surface sets entry off it names nothing", () => {
  rendered = renderForTest(<ViewerPane {...viewWithTargets({ parts: [CHURCH()], criterionId: "1" })} />);
  const scene = FakeViewerScene.latest!;
  act(() => scene.sendPointerRay(towardsTheWall(1)));
  expect(scene.pointerText).toBe("View target: Church");
  act(() => scene.sendPointerRay(towardsTheWall(20)));
  expect(scene.pointerText).toBeNull();
  act(() => scene.sendPointerRay(towardsTheWall(1)));
  act(() => scene.sendPointerRay(null));
  expect(scene.pointerText).toBeNull();
  openLayersMenu();
  click(entryInput());
  expect(scene.pointerRayListenerCount()).toBe(0);
  act(() => scene.sendPointerRay(towardsTheWall(1)));
  expect(scene.pointerText).toBeNull();
});

test("a criterion without targets draws no targets' layer", () => {
  rendered = renderForTest(<ViewerPane {...viewWithTargets(null)} />);
  expect(FakeViewerScene.latest!.layersWithObjects()).not.toContain("view_targets");
  rendered.rerender(<ViewerPane {...viewWithTargets({ parts: [], criterionId: "1" })} />);
  expect(FakeViewerScene.latest!.layersWithObjects()).not.toContain("view_targets");
});

test("under Still seen the targets are patches on the ramp with the legend 0 % to 100 %, and pointing at a patch gives its share", () => {
  rendered = renderForTest(<ViewerPane {...viewWithTargets({ parts: [CHURCH()], criterionId: "1", shades: CHURCH_SHADES })} />);
  const scene = FakeViewerScene.latest!;
  openLayersMenu();
  click(shadingButtons()[1]);
  expect(targetsLayer().children.map((child) => child.name)).toEqual(["view_target_Church", "view_unseen_patches"]);
  expect(legendText()).toContain("View remaining");
  expect(legendText()).toContain(`0${NBSP}%`);
  expect(legendText()).toContain(`100${NBSP}%`);
  act(() => scene.sendPointerRay(towardsTheWall(0.5)));
  expect(scene.pointerText).toBe(`80${NBSP}% of the view across the empty site remains here`);
  act(() => scene.sendPointerRay(towardsTheWall(1.5)));
  expect(scene.pointerText).toBe("Not visible from any test point, even on an empty site");
  click(shadingButtons()[0]);
  expect(legendText()).not.toContain("View remaining");
  act(() => scene.sendPointerRay(towardsTheWall(0.5)));
  expect(scene.pointerText).toBe("View target: Church");
});

test("the patches of a file gone from the project are drawn without a target of its own, and follow the Surface sets tick", () => {
  const goneShades = [{ ...CHURCH_SHADES[0], name: "Tower", file: "tower.obj" }];
  rendered = renderForTest(<ViewerPane {...viewWithTargets({ parts: [], criterionId: "1", shades: goneShades })} />);
  const scene = FakeViewerScene.latest!;
  openLayersMenu();
  click(shadingButtons()[1]);
  expect(targetsLayer().children.map((child) => child.name)).toEqual(["view_target_Tower", "view_unseen_patches"]);
  expect(legendText()).toContain("View remaining");
  click(entryInput());
  expect(scene.visibleLayers.has("view_targets")).toBe(false);
  expect(legendText()).not.toContain("View remaining");
});

test("with every row unticked the targets, the patches of a file gone from the project and the legend View still seen are not drawn", () => {
  const goneShades = [{ ...CHURCH_SHADES[0], name: "Tower", file: "tower.obj" }];
  const ofTicks = (unticked: string[]) => <ViewerPane {...surfaceSetsView(setsOf(VIEWS, unticked))} mode="view" viewTargets={{ parts: [], criterionId: "1", shades: goneShades }} />;
  rendered = renderForTest(ofTicks([]));
  openLayersMenu();
  click(shadingButtons()[1]);
  expect(FakeViewerScene.latest!.visibleLayers.has("view_targets")).toBe(true);
  expect(legendText()).toContain("View remaining");
  rendered.rerender(ofTicks(ALL_FILES));
  expect(FakeViewerScene.latest!.visibleLayers.has("view_targets")).toBe(false);
  expect(legendText()).not.toContain("View remaining");
});

test("the shaded targets are dimmed with the criterion's other results when they are out of date; the outlines are not", () => {
  rendered = renderForTest(<ViewerPane {...viewWithTargets({ parts: [CHURCH()], criterionId: "1", shades: CHURCH_SHADES })} dimmedLayers={["view_targets"]} />);
  const stamp = () => rendered!.container.querySelector(".viewer-out-of-date");
  expect(FakeViewerScene.latest!.dimmed.has("view_targets")).toBe(false);
  expect(stamp()).toBeNull();
  openLayersMenu();
  click(shadingButtons()[1]);
  expect(FakeViewerScene.latest!.dimmed.has("view_targets")).toBe(true);
  expect(FakeViewerScene.latest!.dimmed.has("test_surfaces")).toBe(false);      // only the patches dim
  expect(stamp()).not.toBeNull();
  click(entryInput());                                                             // the patches hidden: no stamp
  expect(stamp()).toBeNull();
});

test("the pointer text of the distant features' band still works beside the targets", () => {
  rendered = renderForTest(<ViewerPane {...viewWithBand("view")} viewTargets={{ parts: [CHURCH()], criterionId: "1" }} />);
  const scene = FakeViewerScene.latest!;
  act(() => scene.sendPointerRay(rayToBand(201, -3)));
  expect(scene.pointerText).toBe("Sea, bearing 200 to 202, altitude -4 to -2");
});

test("a target in front of a set is named, not the set", () => {
  const surfaceSets = surfaceSetDrawingOf(SETS, VIEWS, new Set(), { "daylight.obj": targetWall().translate(0, 2, 0) });
  const view = (viewTargets: ViewerPaneProps["viewTargets"]) => <ViewerPane {...viewWithTargets(viewTargets)} surfaceSets={surfaceSets} />;
  rendered = renderForTest(view({ parts: [CHURCH()], criterionId: "1" }));
  const scene = FakeViewerScene.latest!;
  act(() => scene.sendPointerRay(towardsTheWall(1)));
  expect(scene.pointerText).toBe("View target: Church");
  rendered.rerender(view(null));
  act(() => scene.sendPointerRay(towardsTheWall(1)));
  expect(scene.pointerText).toBe("daylight: test surface of Views");
});

// The set whose row is pointed at --------------------------------------------------------------------------------------------

const DAYLIGHT: CriterionEntry = { ...VIEWS, name: "Daylight", view_look_at: "features", view_target_files: [], settings: { mode: "daylight" } };
/** The drawing of SETS for *criterion*, each set a flat square of its own: daylight at x 0, church at x 5, pv at x 10. */
const setsApart = (criterion: CriterionEntry | null): SurfaceSetsDrawing => surfaceSetDrawingOf(SETS, criterion, new Set(), {
  "daylight.obj": new THREE.PlaneGeometry(1, 1), "church.obj": new THREE.PlaneGeometry(1, 1).translate(5, 0, 0), "pv.obj": new THREE.PlaneGeometry(1, 1).translate(10, 0, 0),
});
const fromAbove = (x: number) => ({ origin: [x, 0, 10] as [number, number, number], direction: [0, 0, -1] as [number, number, number] });

test("a pointed set is drawn in its own slot, whatever its tick and the layer's", () => {
  const pointedSet = { file: "pv.obj", geometry: new THREE.PlaneGeometry(1, 1) };
  const view = (pointed: ViewerPaneProps["pointedSet"]) => <ViewerPane {...surfaceSetsView(setsOf(VIEWS, ["pv.obj"]))} shownByDefault={[]} pointedSet={pointed} />;
  rendered = renderForTest(view(pointedSet));
  const scene = FakeViewerScene.latest!;
  expect(scene.layers.get("set_highlight")?.getObjectByName("set_highlight_fill")).toBeDefined();
  expect(scene.visibleLayers.has("set_highlight")).toBe(true);
  expect(scene.visibleLayers.has("test_surfaces")).toBe(false);
  rendered.rerender(view(null));
  expect(scene.layers.get("set_highlight") ?? null).toBeNull();
});

test("pointing at a drawn set names it with its use, after the targets", () => {
  rendered = renderForTest(<ViewerPane {...surfaceSetsView(setsApart(DAYLIGHT))} />);
  const scene = FakeViewerScene.latest!;
  const textAt = (x: number) => {
    act(() => scene.sendPointerRay(fromAbove(x)));
    return scene.pointerText;
  };
  expect([textAt(0), textAt(5), textAt(10), textAt(20)]).toEqual(["daylight: test surface of Daylight", "church: not used by Daylight", "pv: not used by Daylight", null]);
  rendered.rerender(<ViewerPane {...surfaceSetsView(setsApart(null))} />);
  expect(textAt(0)).toBe("daylight");
});

test("with the cut on, pointing at a set names it and keeps the cut", () => {
  const surfaceSets = setsApart(DAYLIGHT);
  const view = (pointedSet: ViewerPaneProps["pointedSet"]) =>
    <ViewerPane {...surfaceSetsView(surfaceSets)} testSurfacesCut={{ groupId: "1", z: -1 }} pointedSet={pointedSet} />;
  rendered = renderForTest(view(null));
  const layer = surfacesLayer();
  rendered.rerender(view({ file: "daylight.obj", geometry: new THREE.PlaneGeometry(1, 1) }));
  const scene = FakeViewerScene.latest!;
  act(() => scene.sendPointerRay(fromAbove(0)));
  expect(scene.pointerText).toBe("daylight: test surface of Daylight");
  expect(surfacesLayer()).toBe(layer);
});

test("pointing at a set's row in the Layers menu reports its file, and leaving it none", () => {
  const onSurfaceSetPointed = vi.fn();
  rendered = renderForTest(<ViewerPane {...surfaceSetsView(setsOf(VIEWS))} onSurfaceSetPointed={onSurfaceSetPointed} />);
  openLayersMenu();
  movePointer(null, setRows()[2]);
  movePointer(setRows()[2], null);
  expect(onSurfaceSetPointed.mock.calls).toEqual([["pv.obj"], [null]]);
});

test("while painting with the sets shown, the text at the pointer is still the painting's", () => {
  rendered = renderForTest(<ViewerPane {...viewWithBand("view")} surfaceSets={setsApart(DAYLIGHT)} shownByDefault={["test_surfaces"]} painting={painting()} />);
  const scene = FakeViewerScene.latest!;
  expect(scene.visibleLayers.has("test_surfaces")).toBe(true);
  act(() => scene.sendPointerRay(rayToBand(201, -3)));
  act(() => scene.sendPointerRay(rayToBand(201, -3)));          // the next frame, the same square: the painting writes nothing new
  expect(scene.pointerText).toMatch(/^Bearing 200 to 202, altitude -4 to -2: Sea\./);
});

test("pointing at the context in front of a set names nothing; a set lying on a context face is named", () => {
  // A block 1 m above daylight at x 0, and one whose top is the face church lies on at x 5
  const context = mergeGeometries([new THREE.BoxGeometry(1, 1, 1).translate(0, 0, 2), new THREE.BoxGeometry(1, 1, 1).translate(5, 0, -0.5)]);
  rendered = renderForTest(<ViewerPane {...surfaceSetsView(setsApart(DAYLIGHT))} context={context} shownByDefault={["test_surfaces", "context"]} />);
  const scene = FakeViewerScene.latest!;
  const textAt = (x: number) => {
    act(() => scene.sendPointerRay(fromAbove(x)));
    return scene.pointerText;
  };
  expect([textAt(0), textAt(5), textAt(10)]).toEqual([null, "church: not used by Daylight", "pv: not used by Daylight"]);
});
