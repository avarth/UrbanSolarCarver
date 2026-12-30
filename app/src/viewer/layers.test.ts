import { readFileSync } from "node:fs";
import { expect, test, vi } from "vitest";
import * as THREE from "three";
import { LineSegments2 } from "three/examples/jsm/lines/LineSegments2.js";
import {
  applyLayerAppearance, disposeLayer, baseVolumeLayer, buildingMassingLayer, dimmedAppearance, carvedByCriterionLayer, carvedOutlineSegments, contextLayer, inspectSurfacesLayer, LAYER_NAMES, SURROUNDING_LAYERS, maxVolumeLayer,
  keptColumnTops, pointSizeForVoxel, splitScorePoints, type InspectLayerFile,
  setHighlightLayer, SET_HIGHLIGHT_OPACITY, storeyOfPart, studyValuesLayer, sunStudyLayer, NO_VALUE_COLOUR, testSurfacesLayer, volumeOutline, FAINT_SET_OPACITY, HATCH_LINE_PIXELS, HATCH_PERIOD_PIXELS,
  skippedSurfacesLayer, viewBandLayer, viewPointerLayer, viewStrokeLayer, viewTargetsLayer, type BandFeature, type ViewTargetPart, type ViewTargetShade,
} from "./layers";
import { layerHooks } from "./layer_hooks";
import { isSolidMesh } from "./sun_shading";
import { decodeStudyValues, patchCorners } from "./study_values_decoder";
import { studyValuesOf } from "./study_values_for_test";
import { cividis, colourToken } from "./colour_scales";
import { studyPaletteColour, type StudyPalette } from "./study_palettes";
import type { Point3 } from "./local_origin";
import type { ScorePoints } from "./score_points_decoder";
import type { StudyView } from "./study_values";
import type { ViewBand } from "./view_band";

function scorePoints(indices: number[], scores: number[], kept: number[] | null): ScorePoints {
  return {
    header: { origin: [0, 0, 0], shape: [2, 2, 3], voxel_size: 1, mode: "time-based", scores_kind: "violation_count", weight_unit: "m²·h", score_unit: "m²·h", score_min: 0, score_max: 9, compared_score_max: 9,
              occupied_count: indices.length, point_count: indices.length, thinning_step: 1, has_mask: kept !== null, has_compared_scores: false },
    indices: Uint32Array.from(indices), scores: Float32Array.from(scores), kept: kept && Uint8Array.from(kept), comparedScores: null,
  };
}

test("score points split into kept and carved voxels by the mask", () => {
  const points = scorePoints([0, 1, 2], [1, 5, 9], [1, 1, 0]);
  const centres = Float32Array.from([0.5, 0.5, 0.5, 0.5, 0.5, 1.5, 0.5, 0.5, 2.5]);
  const { kept, carved } = splitScorePoints(points, centres);
  expect(Array.from(kept.scores)).toEqual([1, 5]);
  expect(Array.from(kept.centres)).toEqual([0.5, 0.5, 0.5, 0.5, 0.5, 1.5]);
  expect(Array.from(carved.centres)).toEqual([0.5, 0.5, 2.5]);
});

test("without a mask every voxel is drawn as kept", () => {
  const { kept, carved } = splitScorePoints(scorePoints([0, 1], [1, 2], null), new Float32Array(6));
  expect(kept.scores).toHaveLength(2);
  expect(carved.scores).toHaveLength(0);
});

test("the kept top of a column is the top face of its highest kept voxel, the grid bottom without one", () => {
  // shape (2, 2, 3): column (0, 0) keeps layers 0 and 1; column (1, 1) keeps nothing
  const points = scorePoints([0, 1, 2, 9, 10], [0, 0, 0, 0, 0], [1, 1, 0, 0, 0]);
  const keptTopAt = keptColumnTops(points, [0, 0, 0]);
  expect(keptTopAt(0.5, 0.5)).toBe(2);
  expect(keptTopAt(1, 1)).toBe(2);           // a point within half a voxel of column (0, 0) takes the highest of those columns
  expect(keptTopAt(1.9, 1.9)).toBe(0);
});

// A box 10 by 10 m and 20 m high on the ground: four vertical edges at its corners, four top and four bottom edges.
function boxOutline() {
  return volumeOutline(new THREE.BoxGeometry(10, 10, 20).translate(5, 5, 10));
}

function segmentsOf(values: Float32Array): number[][] {
  return Array.from({ length: values.length / 6 }, (_, segment) => Array.from(values.subarray(segment * 6, segment * 6 + 6)));
}

test("the outline knows the outward horizontal normal of each vertical edge", () => {
  const outline = boxOutline();
  const verticals = segmentsOf(outline.segments).map((segment, index) => ({ segment, normal: Array.from(outline.outwardNormals.subarray(index * 2, index * 2 + 2)) }))
    .filter(({ segment }) => segment[0] === segment[3] && segment[1] === segment[4]);
  expect(verticals).toHaveLength(4);
  const southWest = verticals.find(({ segment }) => segment[0] === 0 && segment[1] === 0)!;
  expect(southWest.normal[0]).toBeCloseTo(-Math.SQRT1_2); expect(southWest.normal[1]).toBeCloseTo(-Math.SQRT1_2);
});

test("the carved outline keeps the top edges and the vertical edges facing the camera, from the kept top up", () => {
  const keptTopAt = (x: number) => (x < 5 ? 8 : 0);
  const drawn = segmentsOf(carvedOutlineSegments(boxOutline(), keptTopAt, [-50, 5]));      // camera to the west
  const verticals = drawn.filter((segment) => segment[0] === segment[3] && segment[1] === segment[4]);
  expect(verticals.map((segment) => [segment[0], segment[1], Math.min(segment[2], segment[5]), Math.max(segment[2], segment[5])]).sort())
    .toEqual([[0, 0, 8, 20], [0, 10, 8, 20]]);         // the two west corners; the east ones are at the back
  const others = drawn.filter((segment) => !(segment[0] === segment[3] && segment[1] === segment[4]));
  expect(others).toHaveLength(4);
  expect(others.every((segment) => segment[2] === 20 && segment[5] === 20)).toBe(true);
});

test("over a fully carved column the vertical edge is drawn from the ground and the bottom edges are not", () => {
  const drawn = segmentsOf(carvedOutlineSegments(boxOutline(), () => 0, [-50, -50]));     // camera to the south-west
  const verticals = drawn.filter((segment) => segment[0] === segment[3] && segment[1] === segment[4]);
  expect(verticals).toHaveLength(1);
  expect([Math.min(verticals[0][2], verticals[0][5]), Math.max(verticals[0][2], verticals[0][5])]).toEqual([0, 20]);
  expect(drawn.some((segment) => segment[2] === 0 && segment[5] === 0)).toBe(false);
});

test("a voxel drawn as a point is as wide as the voxel on screen", () => {
  const voxelSize = 2, fieldOfViewDegrees = 35, viewHeightPixels = 800, depth = 50;
  const pointPixels = (pointSizeForVoxel(voxelSize, fieldOfViewDegrees) * viewHeightPixels / 2) / depth;       // three.js size attenuation
  const voxelPixels = (voxelSize * viewHeightPixels) / (2 * depth * Math.tan((fieldOfViewDegrees * Math.PI) / 360));
  expect(pointPixels).toBeCloseTo(voxelPixels);
});

test("the building massing edges follow the viewport theme", () => {
  document.documentElement.style.setProperty("--colour-ink", "#1f2a30");
  document.documentElement.style.setProperty("--colour-ink-on-dark", "#e6ecee");
  const geometry = new THREE.BoxGeometry(1, 1, 1);
  geometry.userData.partNames = [];
  const massing = buildingMassingLayer(geometry);
  massing.userData.applyTheme("dark");
  const edges = massing.children.find((child) => child instanceof THREE.LineSegments) as THREE.LineSegments;
  expect(`#${(edges.material as THREE.LineBasicMaterial).color.getHexString()}`).toBe("#e6ecee");
  document.documentElement.removeAttribute("style");
});

test("the storey of a building massing part comes from its name", () => {
  expect(storeyOfPart("floor_3_plate_1")).toBe(3);
  expect(storeyOfPart("something_else")).toBeNull();
});

test("a building massing without storeys has none", () => {
  const empty = new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute([], 3));
  empty.userData.partNames = [];
  expect(buildingMassingLayer(empty).userData.storeyCount).toBe(0);
});

test("the carved-by-criterion layer draws each voxel in the colour of the criterion that removed it", () => {
  const layer = carvedByCriterionLayer({
    voxels: { centres: Float32Array.from([0.5, 0.5, 0.5, 1.5, 0.5, 0.5, 2.5, 0.5, 0.5]), criterionIndex: Uint8Array.from([0, 1, 0]), carvedCount: 3, thinningStep: 1 },
    colours: ["#4477aa", "#228833"], voxelSize: 1,
  }) as THREE.InstancedMesh;
  const colourOf = (voxel: number) => {
    const colour = new THREE.Color();
    layer.getColorAt(voxel, colour);
    return colour.getHexString();
  };
  expect(layer.count).toBe(3);
  expect([0, 1, 2].map(colourOf)).toEqual([new THREE.Color("#4477aa"), new THREE.Color("#228833"), new THREE.Color("#4477aa")].map((colour) => colour.getHexString()));
});

test("the carved-by-criterion layer of a grid where nothing was carved is empty", () => {
  const layer = carvedByCriterionLayer({ voxels: { centres: new Float32Array(0), criterionIndex: new Uint8Array(0), carvedCount: 0, thinningStep: 1 }, colours: ["#4477aa"], voxelSize: 1 });
  expect(layer.children).toHaveLength(0);
});

test("the test surfaces layer has one mesh per part in the part's colour, all at full strength; a part without a colour takes the accent, which follows the theme", () => {
  const surfaces = () => new THREE.BoxGeometry(1, 1, 0.1);
  document.documentElement.style.setProperty("--colour-accent", "#0000ff");        // jsdom has no theme tokens
  document.documentElement.style.setProperty("--colour-test-surface-on-dark", "#00ffff");
  const layer = testSurfacesLayer([{ name: "1", colour: "#4477aa", geometry: surfaces() }, { name: "2", colour: "#228833", geometry: surfaces() },
                                   { name: "3", colour: null, geometry: surfaces() }]);
  const materialOf = (name: string) => (layer.getObjectByName(name) as THREE.Mesh).material as THREE.MeshLambertMaterial;
  expect(layer.children.map((child) => child.name)).toEqual(["1", "2", "3"]);
  expect(["1", "2", "3"].map((name) => materialOf(name).opacity)).toEqual([1, 1, 1]);
  expect(["1", "2"].map((name) => materialOf(name).color.getHexString())).toEqual(["4477aa", "228833"]);
  expect(materialOf("3").color.getHexString()).toBe("0000ff");
  layer.userData.applyTheme("dark");
  expect(["1", "2"].map((name) => materialOf(name).color.getHexString())).toEqual(["4477aa", "228833"]);      // a criterion's colour stays
  expect(materialOf("3").color.getHexString()).toBe("00ffff");
  expect(testSurfacesLayer([]).children).toHaveLength(0);
});

test("a faint part is see-through grey, drawn behind the filled parts and casting no shadow", () => {
  document.documentElement.style.setProperty("--colour-test-surface-unused", "#56606a");
  document.documentElement.style.setProperty("--colour-test-surface-unused-on-dark", "#7d8a92");
  const geometry = new THREE.BoxGeometry(1, 1, 0.1);
  const layer = testSurfacesLayer([{ name: "used", colour: "#4477aa", geometry }, { name: "unused", colour: null, faint: true, geometry }]);
  const [filled, faint] = layer.children as THREE.Mesh<THREE.BufferGeometry, THREE.MeshLambertMaterial>[];
  expect(faint.name).toBe("unused");
  expect(faint.material.color.getHexString()).toBe(new THREE.Color("#56606a").getHexString());
  expect([faint.material.opacity, faint.material.depthWrite]).toEqual([FAINT_SET_OPACITY, false]);
  expect(faint.renderOrder).toBeLessThan(filled.renderOrder);
  // Drawn after the opaque used part, it must lose the depth test against it, yet still win against a context face
  expect(faint.material.polygonOffsetFactor).toBeGreaterThan(filled.material.polygonOffsetFactor);
  expect(faint.material.polygonOffsetUnits).toBeGreaterThan(filled.material.polygonOffsetUnits);
  expect(faint.material.polygonOffsetFactor).toBeLessThan(0);
  expect(faint.material.polygonOffsetUnits).toBeLessThan(0);
  expect(isSolidMesh(faint)).toBe(false);
  expect(isSolidMesh(filled)).toBe(true);
  layer.userData.applyTheme("dark");
  expect(faint.material.color.getHexString()).toBe(new THREE.Color("#7d8a92").getHexString());
  expect(filled.material.color.getHexString()).toBe("4477aa");
});

test("a faint part dims with its layer and returns to its opacity when the layer is not dimmed", () => {
  const geometry = new THREE.BoxGeometry(1, 1, 0.1);
  const layer = testSurfacesLayer([{ name: "unused", colour: null, faint: true, geometry }]);
  const material = (layer.children[0] as THREE.Mesh).material as THREE.MeshLambertMaterial;
  applyLayerAppearance(layer, 0.35, 1);
  expect(material.opacity).toBeCloseTo(FAINT_SET_OPACITY * 0.35, 6);
  applyLayerAppearance(layer, 1, 0);
  expect(material.opacity).toBeCloseTo(FAINT_SET_OPACITY, 6);
});

test("the cut clips the used part only; a faint part on the same face stays whole", () => {
  const geometry = new THREE.BoxGeometry(1, 1, 1);
  const layer = testSurfacesLayer([{ name: "used", colour: "#4477aa", geometry }, { name: "unused", colour: null, faint: true, geometry }]);
  layer.userData.cutAt({ part: "used", z: 0.5 });
  const twins = layer.children.filter((child) => (child as THREE.Mesh).geometry === geometry && child.name === "");
  expect(twins).toHaveLength(1);
  expect(((layer.getObjectByName("unused") as THREE.Mesh).material as THREE.Material).clippingPlanes).toBeNull();
  expect(((layer.getObjectByName("used") as THREE.Mesh).material as THREE.Material).clippingPlanes).toHaveLength(1);
});

test("test surfaces are drawn in front of a context or maximum volume face they lie on, instead of flickering through it", () => {
  const geometry = () => new THREE.BoxGeometry(1, 1, 1);
  const surfaces = (testSurfacesLayer([{ name: "1", colour: "#4477aa", geometry: geometry() }]).children[0] as THREE.Mesh).material as THREE.Material;
  const context = (contextLayer(geometry()).children[0] as THREE.Mesh).material as THREE.Material;
  const maxVolume = (baseVolumeLayer(geometry(), "solid").children[0] as THREE.Mesh).material as THREE.Material;
  expect(surfaces.polygonOffset).toBe(true);
  for (const other of [context, maxVolume]) {
    expect(surfaces.polygonOffsetFactor).toBeLessThan(other.polygonOffsetFactor);
    expect(surfaces.polygonOffsetUnits).toBeLessThan(other.polygonOffsetUnits);
  }
  expect(surfaces.polygonOffsetFactor).toBeLessThan(0);      // toward the camera, not only less far back
});

// The study values of Simulate --------------------------------------------------------------------------------------------------

function studyView(range: [number, number], colourBy: "share" | "value" = "value", palette: StudyPalette = "magma") {
  const values = decodeStudyValues(studyValuesOf({ open: [4, 4, 4, 4], envelope: [0, 2, 4, 1.0005] }));
  return { view: { values, column: "envelope", colourBy, range, palette, unit: "h", dimmed: false }, corners: patchCorners(values, [0, 0, 0]) };
}

function setColourTokens() {
  for (const [name, colour] of [["context", "#b9c1c4"], ["terrain", "#cfc8b8"], ["panel", "#ffffff"], ["carved", "#c8553d"], ["storey-low", "#dfe6ea"],
                                ["accent", "#2f5d7c"]]) {
    document.documentElement.style.setProperty(`--colour-${name}`, colour);       // jsdom has no theme tokens
  }
}

/** The colour of each point's patch, as "rrggbb" (all four corners of a patch have it). */
function patchColours(layer: THREE.Object3D): string[] {
  const colours = (layer as THREE.Mesh).geometry.getAttribute("color");
  return Array.from({ length: colours.count / 4 }, (_, point) => {
    const corners = [0, 1, 2, 3].map((corner) => new THREE.Color().fromBufferAttribute(colours as THREE.BufferAttribute, point * 4 + corner).getHexString());
    expect(new Set(corners).size).toBe(1);
    return corners[0];
  });
}

const hexOf = (colour: string) => new THREE.Color(colour).getHexString();
const magma = (t: number) => hexOf(studyPaletteColour("magma", t));

/** The study values layer for *corners*, painted for *view* as ViewerPane paints it once made. */
function paintedStudyLayer(view: StudyView, corners: Float32Array): THREE.Object3D {
  const layer = studyValuesLayer(corners);
  layer.userData.recolour(view);
  return layer;
}

test("the study values layer colours each point's patch by its value, the palette between the two ends of the range", () => {
  setColourTokens();
  const { view, corners } = studyView([0, 4]);
  const layer = paintedStudyLayer(view, corners);
  expect(LAYER_NAMES).toContain("study_values");
  const geometry = (layer as THREE.Mesh).geometry;
  expect(geometry.getAttribute("position").count).toBe(4 * 4);
  expect(Array.from(geometry.index!.array.slice(0, 6))).toEqual([0, 1, 2, 0, 2, 3]);
  expect(patchColours(layer)).toEqual([magma(0), magma(0.5), magma(1), magma(1.0005 / 4)]);
  expect(layer.userData.summary).toBe("4 points");
});

test("values beyond an end of the range take that end's colour, not a colour of their own", () => {
  setColourTokens();
  // Range 1 to 3: 0 is below the low end, 4 above the high end, 1.0005 just above the low end.
  const { view, corners } = studyView([1, 3]);
  expect(patchColours(paintedStudyLayer(view, corners))).toEqual([magma(0), magma(0.5), magma(1), magma(0)]);
});

test("by share each point is coloured by its value over its no-build value in percent; no no-build value counts as 100 %", () => {
  setColourTokens();
  // Open 4, 8, 4, 0 and envelope 0, 4, 4, 0: shares 0, 50 and 100 % (the second point's value is the highest of the envelope, yet
  // half of its own no-build value), and 100 % for a point the no-build case gives nothing (it loses nothing).
  const values = decodeStudyValues(studyValuesOf({ open: [4, 8, 4, 0], envelope: [0, 4, 4, 0] }));
  const view = { values, column: "envelope", colourBy: "share" as const, range: [0, 100] as [number, number],
                 palette: "magma" as const, unit: "h", dimmed: false };
  const layer = paintedStudyLayer(view, patchCorners(values, [0, 0, 0]));
  expect(patchColours(layer)).toEqual([magma(0), magma(0.5), magma(1), magma(1)]);
  layer.userData.recolour({ ...view, range: [50, 100] });        // the range in percent: 50 % and below take the low end's colour
  expect(patchColours(layer)).toEqual([magma(0), magma(0), magma(1), magma(1)]);
});

test("a point of a view study without a value is grey, by value and by share", () => {
  setColourTokens();
  const values = { ...decodeStudyValues(studyValuesOf({ open: [4, 4, 4], envelope: [0, 2, 4] })), leftOut: Uint8Array.from([2, 0, 0]) };
  const view = { values, column: "envelope", colourBy: "value" as const, range: [0, 4] as [number, number], palette: "magma" as const, unit: "%", dimmed: false };
  const layer = paintedStudyLayer(view, patchCorners(values, [0, 0, 0]));
  expect(patchColours(layer)).toEqual([hexOf(NO_VALUE_COLOUR), magma(0.5), magma(1)]);
  layer.userData.recolour({ ...view, colourBy: "share", range: [0, 100] });
  expect(patchColours(layer)).toEqual([hexOf(NO_VALUE_COLOUR), magma(0.5), magma(1)]);
});

test("a new range or palette recolours the same layer in place", () => {
  setColourTokens();
  const { view, corners } = studyView([0, 4]);
  const layer = paintedStudyLayer(view, corners);
  const colours = (layer as THREE.Mesh).geometry.getAttribute("color") as THREE.BufferAttribute;
  const version = colours.version;
  layer.userData.recolour({ ...view, range: [2, 4] });
  expect(patchColours(layer)).toEqual([magma(0), magma(0), magma(1), magma(0)]);
  expect(colours.version).toBeGreaterThan(version);          // uploaded again
  layer.userData.recolour({ ...view, palette: "viridis" });
  expect(patchColours(layer)[2]).toBe(hexOf(studyPaletteColour("viridis", 1)));
});

test("a study on nothing draws its no-build column", () => {
  setColourTokens();
  const values = decodeStudyValues(studyValuesOf({ open: [0, 2, 4] }));
  const layer = paintedStudyLayer({ values, column: "open", colourBy: "value", range: [0, 4], palette: "magma", unit: "h", dimmed: false },
                                  patchCorners(values, [0, 0, 0]));
  expect(patchColours(layer)).toEqual([magma(0), magma(0.5), magma(1)]);
});

test("the share of 527,633 points is drawn in under 1 s: the no-build tolerance is found once, not once per point", () => {
  // The first build scanned the whole open column once per point to find the tolerance while colouring, about 2.8e11 steps on
  // District's 527,633 points, which froze the browser. This times that path: the layer by share.
  // The bound is 1 s, not 200 ms: it passes alone in 77 to 90 ms but took 329 ms in a full run under load, and the O(N²) path
  // it guards takes seconds, so 1 s still tells them apart.
  setColourTokens();
  colourToken("accent");       // jsdom's first getComputedStyle takes about 80 ms once (a browser's is warm): not the path timed
  const count = 527_633;
  const open = Array.from({ length: count }, (_, point) => ((point * 7919) % 1000) / 100);
  const values = decodeStudyValues(studyValuesOf({ open, envelope: open.map((value) => value * 0.9) }));
  const corners = patchCorners(values, [0, 0, 0]);
  const started = performance.now();
  const layer = paintedStudyLayer({ values, column: "envelope", colourBy: "share", range: [0, 100], palette: "magma", unit: "h", dimmed: false }, corners);
  const elapsed = performance.now() - started;
  expect(layer.userData.summary).toBe("527 633 points");
  expect(elapsed).toBeLessThan(1000);
});

test("study values are drawn in front of the test surfaces they lie on, unlit, and leave the corners they are given as they are", () => {
  setColourTokens();
  const { view, corners } = studyView([0, 4]);
  const before = Float32Array.from(corners);
  const layer = paintedStudyLayer(view, corners) as THREE.Mesh;
  const material = layer.material as THREE.MeshBasicMaterial;
  expect(material).toBeInstanceOf(THREE.MeshBasicMaterial);
  const surfaces = (testSurfacesLayer([{ name: "1", colour: null, geometry: new THREE.BoxGeometry(1, 1, 1) }]).children[0] as THREE.Mesh).material as THREE.Material;
  expect(material.polygonOffset).toBe(true);
  expect(material.polygonOffsetFactor).toBeLessThan(surfaces.polygonOffsetFactor);
  expect(material.polygonOffsetUnits).toBeLessThan(surfaces.polygonOffsetUnits);
  expect(material.side).toBe(THREE.DoubleSide);
  expect(Array.from(corners)).toEqual(Array.from(before));
});

// The surface orientation layer of Inspect -----------------------------------------------------------------------------------------

/** Three triangles in two surfaces: triangles 0 and 1 are surface 0 (a unit square in the x-y plane, 1 m^2), triangle 2 is surface 1 (a 4 m^2 wall). */
function inspectFile(overrides: Partial<InspectLayerFile> = {}): InspectLayerFile {
  return {
    fileName: "facades.obj",
    corners: Float32Array.from([0, 0, 0, 1, 0, 0, 1, 1, 0,   0, 0, 0, 1, 1, 0, 0, 1, 0,   5, 0, 0, 7, 0, 0, 5, 0, 2]),
    surfaceOfTriangle: Uint32Array.from([0, 0, 1]),
    surfaces: [{ centre: [0.5, 0.5, 0], normal: [0, 0, 1], area: 1 }, { centre: [5.5, 0, 0.5], normal: [0, -1, 0], area: 4 }],
    turned: new Set<number>(),
    selected: true,
    ...overrides,
  };
}

const SURFACE_BACK = "#c2610a", SURFACE_BACK_ON_DARK = "#f0a050", TEST_SURFACE_ON_DARK = "#6fa0c4";

function setInspectColourTokens() {
  setColourTokens();
  for (const [name, colour] of [["surface-back", SURFACE_BACK], ["surface-back-on-dark", SURFACE_BACK_ON_DARK], ["test-surface-on-dark", TEST_SURFACE_ON_DARK],
                                ["ink", "#1f2a30"], ["ink-on-dark", "#e6ecee"]]) {
    document.documentElement.style.setProperty(`--colour-${name}`, colour);
  }
}

/** The front and back meshes of a file of an inspect layer. */
function meshesOf(layer: THREE.Object3D, fileIndex = 0): { front: THREE.Mesh; back: THREE.Mesh } {
  const meshes = layer.children[fileIndex].children.filter((child): child is THREE.Mesh => child instanceof THREE.Mesh && !(child instanceof LineSegments2));
  const front = meshes.find((mesh) => (mesh.material as THREE.Material).side === THREE.FrontSide)!;
  const back = meshes.find((mesh) => (mesh.material as THREE.Material).side === THREE.BackSide)!;
  return { front, back };
}

const indexOf = (mesh: THREE.Mesh) => Array.from(mesh.geometry.index!.array);
const colourOf = (mesh: THREE.Mesh) => (mesh.material as THREE.MeshLambertMaterial).color.getHexString();

test("the surface orientation layer and the sun tool's are the last of the layers; it draws each file as a front mesh and a back mesh on one geometry", () => {
  setInspectColourTokens();
  expect(LAYER_NAMES.slice(-2)).toEqual(["inspect_surfaces", "sun_study"]);
  const layer = inspectSurfacesLayer([inspectFile()], { arrows: false });
  const { front, back } = meshesOf(layer);
  expect(front.geometry).toBe(back.geometry);
  expect(front.geometry.getAttribute("position").count).toBe(9);
  expect(layer.userData.summary).toBe("2 surfaces");
  expect(colourOf(front)).toBe("2f5d7c");
  expect(colourOf(back)).toBe(hexOf(SURFACE_BACK));
});

test("the colours follow the viewport theme: the front in the test surface colour of the theme, the back in the orange that reads on it", () => {
  setInspectColourTokens();
  const layer = inspectSurfacesLayer([inspectFile()], { arrows: true });
  const { front, back } = meshesOf(layer);
  layer.userData.applyTheme("dark");
  expect(colourOf(front)).toBe(hexOf(TEST_SURFACE_ON_DARK));
  expect(colourOf(back)).toBe(hexOf(SURFACE_BACK_ON_DARK));
  layer.userData.applyTheme("light");
  expect(colourOf(front)).toBe("2f5d7c");
  expect(colourOf(back)).toBe(hexOf(SURFACE_BACK));
});

test("the back colour has a token for the light viewport and one for the dark viewport, each apart from the test surface colour it is seen against", async () => {
  const { readFileSync } = await import("node:fs");
  const tokens = readFileSync("src/theme/tokens.css", "utf8");
  const token = (name: string) => tokens.match(new RegExp(`--colour-${name}:\\s*(#[0-9a-fA-F]{6})`))![1].toLowerCase();
  expect(token("surface-back")).not.toBe(token("accent"));
  expect(token("surface-back-on-dark")).not.toBe(token("test-surface-on-dark"));
  expect(token("surface-back")).not.toBe(token("surface-back-on-dark"));
});

test("a turned surface has the winding of its triangles swapped in the index, and no other surface does", () => {
  setInspectColourTokens();
  const { front } = meshesOf(inspectSurfacesLayer([inspectFile()], { arrows: false }));
  expect(indexOf(front)).toEqual([0, 1, 2, 3, 4, 5, 6, 7, 8]);
  const turned = meshesOf(inspectSurfacesLayer([inspectFile({ turned: new Set([1]) })], { arrows: false }));
  expect(indexOf(turned.front)).toEqual([0, 1, 2, 3, 4, 5, 6, 8, 7]);
  const bothTurned = meshesOf(inspectSurfacesLayer([inspectFile({ turned: new Set([0, 1]) })], { arrows: false }));
  expect(indexOf(bothTurned.back)).toEqual([0, 2, 1, 3, 5, 4, 6, 8, 7]);
});

test("a file that is not selected is drawn at 35 % strength, a selected one at full strength, and both can be dimmed", () => {
  setInspectColourTokens();
  const layer = inspectSurfacesLayer([inspectFile(), inspectFile({ fileName: "roofs.obj", selected: false })], { arrows: true });
  const opacities = (fileIndex: number) => layer.children[fileIndex].children.map((child) => ((child as THREE.Mesh).material as THREE.Material).opacity);
  expect(opacities(0).every((opacity) => opacity === 1)).toBe(true);
  expect(opacities(1).every((opacity) => opacity === 0.35)).toBe(true);
  expect(layer.children[1].children.length).toBe(layer.children[0].children.length);
  applyLayerAppearance(layer, 0.35, 1);
  expect(opacities(0)[0]).toBeCloseTo(0.35);
  expect(opacities(1)[0]).toBeCloseTo(0.35 * 0.35);
});

test("a dimmed study keeps its colours, muted and opaque; other dimmed layers fade to a grey at 35 %", () => {
  expect(dimmedAppearance("study_values")).toEqual([1, 1]);        // full grey (decided 2026-11-07), still opaque
  expect(dimmedAppearance("kept_voxels")).toEqual([0.35, 1]);
  expect(dimmedAppearance("envelope")).toEqual([0.35, 1]);
});

test("the sun tool's layer draws the hour lines with their labels, the day's arc, and the sun only when it is up", () => {
  setColourTokens();
  const textContext = { font: "", fillStyle: "", textBaseline: "", measureText: () => ({ width: 40 }), fillText() {}, beginPath() {}, arc() {}, fill() {} };
  const getContext = vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(((kind: string) => (kind === "2d" ? textContext : null)) as never);
  const objects = { keyDays: [[[0, -1, 0], [0, 0, 1]] as Point3[]], hourLines: [{ hour: 12, label: "12 h", runs: [[[0, -1, 0.1], [0, -0.9, 0.4]] as Point3[]], labelAt: [0, -0.9, 0.4] as Point3 }],
                    day: [[[1, 0, 0], [0, -0.7, 0.7], [-1, 0, 0]] as Point3[]], sun: [0, -0.7, 0.7] as Point3 };
  const sprites = (layer: THREE.Object3D) => layer.children.filter((child) => child instanceof THREE.Sprite).length;
  const withSun = sunStudyLayer(objects, { centre: [0, 0, 0], radius: 1 });
  expect(withSun.children.some((child) => child instanceof LineSegments2)).toBe(true);
  expect(sprites(withSun)).toBe(2);                       // the hour label and the sun
  expect(sprites(sunStudyLayer({ ...objects, sun: null }, { centre: [0, 0, 0], radius: 1 }))).toBe(1);
  getContext.mockRestore();
});

test("there is one arrow per surface, and none without arrows", () => {
  setInspectColourTokens();
  const files = [inspectFile(), inspectFile({ fileName: "roofs.obj" })];
  expect(inspectSurfacesLayer(files, { arrows: true }).userData.arrowCount).toBe(4);
  const without = inspectSurfacesLayer(files, { arrows: false });
  expect(without.userData.arrowCount).toBe(0);
  expect(without.children.flatMap((file) => file.children).some((child) => child instanceof LineSegments2)).toBe(false);
});

/** The shaft of each arrow of a file: the first of the five segments the arrow is drawn with. */
function shaftsOf(layer: THREE.Object3D, fileIndex = 0): { from: number[]; to: number[] }[] {
  const lines = layer.children[fileIndex].children.find((child) => child instanceof LineSegments2) as LineSegments2;
  const starts = lines.geometry.getAttribute("instanceStart"), ends = lines.geometry.getAttribute("instanceEnd");
  const segments = Array.from({ length: starts.count }, (_, at) => ({ from: [starts.getX(at), starts.getY(at), starts.getZ(at)], to: [ends.getX(at), ends.getY(at), ends.getZ(at)] }));
  return segments.filter((_, at) => at % 5 === 0);
}

test("an arrow runs from the centre of its surface along the normal, negated when the surface is turned; 0.3 sqrt(area) m long, at least 1 m, at most 10 m", () => {
  setInspectColourTokens();
  const small = { centre: [0, 0, 0] as [number, number, number], normal: [0, 0, 1] as [number, number, number], area: 4 };      // 0.6 m: raised to 1 m
  const middle = { centre: [10, 0, 0] as [number, number, number], normal: [1, 0, 0] as [number, number, number], area: 100 };        // 3 m
  const huge = { centre: [0, 20, 0] as [number, number, number], normal: [0, 1, 0] as [number, number, number], area: 1_000_000 };    // 300 m: capped to 10 m
  const file = inspectFile({ surfaces: [small, middle, huge], surfaceOfTriangle: Uint32Array.from([0, 1, 2]), turned: new Set([1]) });
  const shafts = shaftsOf(inspectSurfacesLayer([file], { arrows: true }));
  expect(shafts).toHaveLength(3);
  const reach = (shaft: { from: number[]; to: number[] }) => shaft.to.map((value, axis) => Math.round((value - shaft.from[axis]) * 1000) / 1000);
  expect(shafts[0].from).toEqual([0, 0, 0]);
  expect(reach(shafts[0])).toEqual([0, 0, 1]);
  expect(shafts[1].from).toEqual([10, 0, 0]);
  expect(reach(shafts[1])).toEqual([-3, 0, 0]);       // turned: against the normal
  expect(reach(shafts[2])).toEqual([0, 10, 0]);
});

test("fileAndSurfaceOf maps the triangle that was hit to its file and surface, and anything else to null", () => {
  setInspectColourTokens();
  const layer = inspectSurfacesLayer([inspectFile(), inspectFile({ fileName: "roofs.obj", surfaceOfTriangle: Uint32Array.from([1, 1, 0]) })], { arrows: true });
  const hit = (object: THREE.Object3D, faceIndex: number | undefined) => ({ object, faceIndex, distance: 1, point: new THREE.Vector3() }) as THREE.Intersection;
  expect(layer.userData.fileAndSurfaceOf(hit(meshesOf(layer, 0).front, 0))).toEqual({ fileName: "facades.obj", surface: 0 });
  expect(layer.userData.fileAndSurfaceOf(hit(meshesOf(layer, 0).back, 2))).toEqual({ fileName: "facades.obj", surface: 1 });
  expect(layer.userData.fileAndSurfaceOf(hit(meshesOf(layer, 1).front, 0))).toEqual({ fileName: "roofs.obj", surface: 1 });
  expect(layer.userData.fileAndSurfaceOf(hit(meshesOf(layer, 1).back, 2))).toEqual({ fileName: "roofs.obj", surface: 0 });
  expect(layer.userData.fileAndSurfaceOf(hit(new THREE.Mesh(), 0))).toBeNull();
  expect(layer.userData.fileAndSurfaceOf(hit(meshesOf(layer, 0).front, undefined))).toBeNull();
});

test("an arrow cannot be hit: the arrow lines take no part in a ray cast", () => {
  setInspectColourTokens();
  const layer = inspectSurfacesLayer([inspectFile()], { arrows: true });
  const lines = layer.children[0].children.find((child) => child instanceof LineSegments2) as LineSegments2;
  const hits: THREE.Intersection[] = [];
  lines.raycast(new THREE.Raycaster(new THREE.Vector3(0.5, 0.5, 5), new THREE.Vector3(0, 0, -1)), hits);
  expect(hits).toEqual([]);
});

test("the surface orientation layer leaves the corners it is given as they are, and is drawn in front of the faces it lies on", () => {
  setInspectColourTokens();
  const file = inspectFile();
  const before = Array.from(file.corners);
  const { front, back } = meshesOf(inspectSurfacesLayer([file], { arrows: false }));
  expect(Array.from(file.corners)).toEqual(before);
  for (const mesh of [front, back]) expect((mesh.material as THREE.Material).polygonOffsetFactor).toBeLessThan(0);
});

test("the skipped surfaces are drawn relative to the local origin", () => {
  const layer = skippedSurfacesLayer([{ vertices: [[10, 20, 3], [11, 20, 3], [10, 21, 3]] }], [10, 20, 0]) as THREE.Mesh;
  expect([...layer.geometry.getAttribute("position").array]).toEqual([0, 0, 3, 1, 0, 3, 0, 1, 3]);
  expect(layerHooks(layer).summary).toBe("1 surface");
});

test("the skipped surfaces are drawn in front of the test surfaces they lie on", () => {
  const corners = [[0, 0, 0], [1, 0, 0], [0, 0, 1]];
  const geometry = new THREE.BufferGeometry().setFromPoints(corners.map((corner) => new THREE.Vector3(...corner)));
  const tested = testSurfacesLayer([{ name: "used", colour: null, geometry }]).children[0] as THREE.Mesh<THREE.BufferGeometry, THREE.Material>;
  const skipped = skippedSurfacesLayer([{ vertices: corners }], [0, 0, 0]) as THREE.Mesh<THREE.BufferGeometry, THREE.Material>;
  expect(skipped.material.polygonOffset).toBe(true);
  expect(skipped.material.polygonOffsetFactor).toBeLessThan(tested.material.polygonOffsetFactor);
  expect(skipped.material.polygonOffsetUnits).toBeLessThan(tested.material.polygonOffsetUnits);
});

test("the maximum volume layer is a light see-through solid under its dotted edges, fainter in the later steps; the base volume layer is the opaque solid", () => {
  const box = new THREE.BoxGeometry(10, 10, 30), base = new THREE.BoxGeometry(10, 10, 8);
  const fillOf = (layer: THREE.Object3D) => layer.children.find((child): child is THREE.Mesh => child instanceof THREE.Mesh)!;
  const opacityOf = (mesh: THREE.Mesh) => (mesh.material as THREE.Material).opacity;
  const inputs = maxVolumeLayer(box, "solid"), later = maxVolumeLayer(box, "ghost");
  for (const layer of [inputs, later]) {
    expect(layer.children.some((child) => child instanceof THREE.LineSegments && child.material instanceof THREE.LineDashedMaterial)).toBe(true);
    const fill = fillOf(layer);
    expect(fill.geometry).toBe(box);
    expect((fill.material as THREE.Material).depthWrite).toBe(false);      // what lies inside, the voxels, still draws
    expect(isSolidMesh(fill)).toBe(false);                                 // the sun tool's shadows stay those of the solids
  }
  expect(opacityOf(fillOf(inputs))).toBeGreaterThan(0.1);
  expect(opacityOf(fillOf(inputs))).toBeLessThan(0.35);
  expect(opacityOf(fillOf(later))).toBeLessThan(opacityOf(fillOf(inputs)));
  layerHooks(inputs).applyTheme?.("dark");
  expect(((fillOf(inputs).material as THREE.MeshLambertMaterial).color.getHexString())).toBe(new THREE.Color(colourToken("ink-on-dark")).getHexString());
  layerHooks(inputs).applyTheme?.("light");
  expect(((fillOf(inputs).material as THREE.MeshLambertMaterial).color.getHexString())).toBe(new THREE.Color(colourToken("ink")).getHexString());
  const solid = baseVolumeLayer(base, "solid");
  expect(solid.children.find((child): child is THREE.Mesh => child instanceof THREE.Mesh)!.geometry).toBe(base);
});

test("the surfaces a run leaves out are drawn in the error colour over the selected file, turned or not, and not over a file that is not selected", () => {
  setInspectColourTokens();
  const surfaces = [{ centre: [0.5, 0.5, 0] as Point3, normal: [0, 0, 1] as Point3, area: 1 },
                    { centre: [5.5, 0, 0.5] as Point3, normal: [0, -1, 0] as Point3, area: 4, left_out: "non-planar" }];
  const leftOutOf = (file: InspectLayerFile) => inspectSurfacesLayer([file], { arrows: false }).getObjectByName("left-out") as THREE.Mesh | undefined;
  const drawn = leftOutOf(inspectFile({ surfaces }))!;
  expect(indexOf(drawn)).toEqual([6, 7, 8]);
  expect(colourOf(drawn)).toBe(new THREE.Color(colourToken("error")).getHexString());
  const { front } = meshesOf(inspectSurfacesLayer([inspectFile({ surfaces })], { arrows: false }));
  const pull = (mesh: THREE.Mesh) => (mesh.material as THREE.Material).polygonOffsetUnits;
  expect(pull(drawn)).toBeLessThan(pull(front));          // pulled further forward than the orientation it is drawn over
  expect(leftOutOf(inspectFile({ surfaces, turned: new Set([1]) }))).toBeDefined();
  expect(leftOutOf(inspectFile({ surfaces, selected: false }))).toBeUndefined();
  expect(leftOutOf(inspectFile())).toBeUndefined();
});

test("the surfaces found facing into a mass are drawn in the error colour over the selected file", () => {
  setInspectColourTokens();
  const leftOutOf = (file: InspectLayerFile) => inspectSurfacesLayer([file], { arrows: false }).getObjectByName("left-out") as THREE.Mesh | undefined;
  const drawn = leftOutOf(inspectFile({ facingIntoMass: new Set([0]) }))!;
  expect(indexOf(drawn)).toEqual([0, 1, 2, 3, 4, 5]);
  expect(colourOf(drawn)).toBe(new THREE.Color(colourToken("error")).getHexString());
  expect(leftOutOf(inspectFile({ facingIntoMass: new Set() }))).toBeUndefined();
});

// The view features' band -----------------------------------------------------------------------------------------------------

const SEA: BandFeature = { id: 1, name: "Sea", colour: "#3d85c6", squares: [[100, 13], [101, 13]] };
const HILLS: BandFeature = { id: 2, name: "Hills", colour: "#81b29a", squares: [[5, 20]] };
// The eye 50 m above the ground, the wall 100 m round it: the wall runs from -7.7 m (-30 degrees, below the ground) up to 153.6 m
const BAND: ViewBand = { eye: [0, 0, 50], radius: 100, groundZ: 0, bottomDeg: -30 };
const GREY = "#9aa3a7";
const FEATURES_ONLY = { spotlight: false };
const tanDeg = (degrees: number) => Math.tan((degrees * Math.PI) / 180);

function setBandColourTokens() {
  setColourTokens();
  for (const [name, colour] of [["muted", GREY], ["muted-on-dark", "#7d878c"], ["ink", "#1f2a30"], ["ink-on-dark", "#e6ecee"]]) document.documentElement.style.setProperty(`--colour-${name}`, colour);
}

const featureMeshes = (layer: THREE.Object3D) => layer.children.filter((child): child is THREE.Mesh => child instanceof THREE.Mesh);
const quadsOf = (mesh: THREE.Mesh) => mesh.geometry.getAttribute("position").count / 6;
/** The colour of the quad (two triangles, six vertices) at *index* of the mesh, as "rrggbb". */
function quadColour(mesh: THREE.Mesh, index: number): string {
  const colours = mesh.geometry.getAttribute("color");
  return new THREE.Color(colours.getX(index * 6), colours.getY(index * 6), colours.getZ(index * 6)).getHexString();
}
const cornersOf = (object: THREE.Mesh | THREE.LineSegments | THREE.Line) => {
  const positions = object.geometry.getAttribute("position");
  return Array.from({ length: positions.count }, (_, index) => new THREE.Vector3().fromBufferAttribute(positions, index));
};

test("the band layer has one quad per painted square, in the feature's colour, and none for an empty list or a feature without squares", () => {
  setBandColourTokens();
  const layer = viewBandLayer([SEA, HILLS, { id: 3, name: "Empty", colour: "#ff0000", squares: [] }], BAND, 0, FEATURES_ONLY);
  const meshes = featureMeshes(layer);
  expect(meshes.map(quadsOf)).toEqual([2, 1]);
  expect([quadColour(meshes[0], 0), quadColour(meshes[0], 1), quadColour(meshes[1], 0)]).toEqual(["3d85c6", "3d85c6", "81b29a"].map((hex) => new THREE.Color(`#${hex}`).getHexString()));
  expect(featureMeshes(viewBandLayer([], BAND, 0, FEATURES_ONLY))).toHaveLength(0);
});

test("a feature's squares are one see-through mesh seen from both sides, each square where its sight lines meet the wall, the lowest row below the ground", () => {
  setBandColourTokens();
  const mesh = featureMeshes(viewBandLayer([{ ...SEA, squares: [[100, 13]] }], BAND, 0, FEATURES_ONLY))[0];       // bearings 200 to 202, altitudes -4 to -2
  const corners = cornersOf(mesh);
  for (const corner of corners) expect(Math.hypot(corner.x, corner.y)).toBeCloseTo(100, 4);
  expect(Math.min(...corners.map((corner) => corner.z))).toBeCloseTo(50 + 100 * tanDeg(-4));
  expect(Math.max(...corners.map((corner) => corner.z))).toBeCloseTo(50 + 100 * tanDeg(-2));
  const material = mesh.material as THREE.MeshBasicMaterial;
  expect([material.side, material.transparent, material.depthWrite]).toEqual([THREE.DoubleSide, true, false]);
  const lowest = featureMeshes(viewBandLayer([{ ...SEA, squares: [[100, 0], [100, 13]] }], BAND, 0, FEATURES_ONLY))[0];     // -30 to -28 and -4 to -2
  expect(quadsOf(lowest)).toBe(2);
  const lowestCorners = cornersOf(lowest);
  for (const corner of lowestCorners) expect(Math.hypot(corner.x, corner.y)).toBeCloseTo(100, 4);        // no floor: every vertex on the wall
  expect(Math.min(...lowestCorners.map((corner) => corner.z))).toBeCloseTo(50 + 100 * tanDeg(-30), 4);    // under the ground, at -7.7 m
});

test("the active feature is drawn stronger than the others", () => {
  setBandColourTokens();
  const opacities = (activeId?: number) => featureMeshes(viewBandLayer([SEA, HILLS], BAND, 0, { spotlight: false, activeId })).map((mesh) => (mesh.material as THREE.Material).opacity);
  const [plainSea, plainHills] = opacities();
  expect(plainSea).toBe(plainHills);
  const [activeSea, otherHills] = opacities(1);
  expect(activeSea).toBeGreaterThan(otherHills);
  expect(activeSea).toBeLessThan(1);                  // the model behind the near side stays readable
  expect(otherHills).toBeCloseTo(plainHills);
});

test("shades colour squares on one ramp whatever the feature, stronger than plain squares; a square without a shade keeps its colour", () => {
  setBandColourTokens();
  const shades = new Map<string, number | null>([["100,13", 1], ["101,13", 0], ["5,20", 0.5]]);
  const layer = viewBandLayer([{ ...SEA, squares: [[100, 13], [101, 13], [102, 13]] }, HILLS], BAND, 0, { spotlight: false, shades });
  const [sea, hills] = featureMeshes(layer);
  const hex = (colour: string) => new THREE.Color(colour).getHexString();
  expect([quadColour(sea, 0), quadColour(sea, 1), quadColour(sea, 2), quadColour(hills, 0)]).toEqual([hex(cividis(1)), hex(cividis(0)), hex(SEA.colour), hex(cividis(0.5))]);
  expect(cividis(0)).not.toBe(cividis(1));
  const plain = featureMeshes(viewBandLayer([SEA], BAND, 0, FEATURES_ONLY))[0];
  expect((sea.material as THREE.Material).opacity).toBeGreaterThan((plain.material as THREE.Material).opacity);
});

test("a square no test point sees on an empty site is left out of its feature's shaded squares and drawn faint in the muted tone of the theme", () => {
  setBandColourTokens();
  const shades = new Map<string, number | null>([["100,13", 0.5], ["101,13", null], ["5,20", null]]);
  const layer = viewBandLayer([SEA, HILLS], BAND, 0, { spotlight: false, shades });
  const meshes = featureMeshes(layer);
  expect(meshes.map((mesh) => mesh.name)).toEqual(["view_feature_1", "view_unseen_squares"]);       // Hills has no shaded square left
  const [sea, unseen] = meshes;
  expect(quadsOf(sea)).toBe(1);
  expect(quadsOf(unseen)).toBe(2);
  const unseenMaterial = unseen.material as THREE.MeshBasicMaterial;
  expect(unseenMaterial.color.getHexString()).toBe(new THREE.Color(GREY).getHexString());
  expect(unseenMaterial.opacity).toBeLessThan((sea.material as THREE.Material).opacity);
  expect(unseenMaterial.side).toBe(THREE.DoubleSide);                        // the whole cylinder, as the squares
  layerHooks(layer).applyTheme!("dark");
  expect(unseenMaterial.color.getHexString()).toBe(new THREE.Color("#7d878c").getHexString());
});

const named = (layer: THREE.Object3D, name: string) => layer.children.find((child) => child.name === name);
const skylineScreenOf = (layer: THREE.Object3D) => layer.children.find((child): child is THREE.Mesh => child instanceof THREE.Mesh && child.name === "band_skyline");
const spotlitOf = (layer: THREE.Object3D) => ["band_grid", "band_horizon", "band_skyline"].map((name) => named(layer, name)!);

test("without spotlight the band draws its features only: no line, no letter, no grey picture, no pointer hook", () => {
  setBandColourTokens();
  const layer = viewBandLayer([SEA, HILLS], BAND, 0, { spotlight: false, skyline: new THREE.CubeTexture() });
  expect(layer.children.map((child) => child.name)).toEqual(["view_feature_1", "view_feature_2"]);
  expect(layer.children.some((child) => child instanceof THREE.Line || child instanceof THREE.Sprite)).toBe(false);
  expect(layerHooks(layer).setPointer).toBeUndefined();
  expect(layerHooks(layer).followCamera).toBeUndefined();
});

test("with spotlight the grid, the horizon line and the grey picture are there, hidden until the pointer gives a direction, and a move only changes a uniform", () => {
  setBandColourTokens();
  const layer = viewBandLayer([SEA], BAND, 0, { spotlight: true, skyline: new THREE.CubeTexture() });
  const [grid, horizon, screen] = spotlitOf(layer);
  expect([grid, horizon].every((lines) => lines instanceof THREE.LineSegments)).toBe(true);
  expect(screen).toBeInstanceOf(THREE.Mesh);
  expect([grid, horizon, screen].map((object) => object.visible)).toEqual([false, false, false]);       // the pointer is not over the screen yet
  const children = [...layer.children];
  const geometries = [grid, horizon, screen].map((object) => (object as THREE.Mesh).geometry);
  const pointer = ((grid as THREE.LineSegments).material as THREE.ShaderMaterial).uniforms.pointer;

  layerHooks(layer).setPointer!([0, 2, 0]);
  expect([grid, horizon, screen].map((object) => object.visible)).toEqual([true, true, true]);
  expect(pointer.value.toArray()).toEqual([0, 1, 0]);
  layerHooks(layer).setPointer!([1, 0, 0]);
  expect(pointer.value.toArray()).toEqual([1, 0, 0]);
  for (const object of [horizon, screen]) expect(((object as THREE.Mesh).material as THREE.ShaderMaterial).uniforms.pointer).toBe(pointer);       // one uniform for all three
  expect(layer.children).toEqual(children);                                                    // nothing built again
  expect([grid, horizon, screen].map((object) => (object as THREE.Mesh).geometry)).toEqual(geometries);
  layerHooks(layer).setPointer!(null);
  expect([grid, horizon, screen].map((object) => object.visible)).toEqual([false, false, false]);
});

test("every fifth line is a major line that stays at any zoom; the fine lines fade out as the squares get small on screen, by a uniform", () => {
  setBandColourTokens();
  const layer = viewBandLayer([], BAND, 0, { spotlight: true });
  const [fine, major, horizon] = ["band_grid", "band_grid_major", "band_horizon"].map((name) => named(layer, name) as THREE.LineSegments);
  const strengthOf = (lines: THREE.LineSegments) => (lines.material as THREE.ShaderMaterial).uniforms.lineStrength.value as number;
  const directionsOf = (lines: THREE.LineSegments) => {
    const directions = lines.geometry.getAttribute("skyDirection");
    return Array.from({ length: directions.count }, (_, index) => new THREE.Vector3().fromBufferAttribute(directions, index));
  };
  // A major segment runs along a bearing or an altitude that is a multiple of 10 degrees; a fine one along neither
  const degrees = (radians: number) => (radians * 180) / Math.PI;
  const onTen = (value: number) => Math.abs(value / 10 - Math.round(value / 10)) < 1e-6;
  const segmentOnTen = (lines: THREE.LineSegments, segment: number) => {
    const [a, b] = directionsOf(lines).slice(segment * 2, segment * 2 + 2);
    const [altA, altB] = [a, b].map((direction) => degrees(Math.asin(direction.z)));
    if (Math.abs(altA - altB) < 1e-6) return onTen(altA);                                       // along an altitude
    return onTen((degrees(Math.atan2(a.x, a.y)) + 360) % 360);                                  // along a bearing
  };
  for (const segment of [0, 1, 7, 50, 333]) expect(segmentOnTen(major, segment)).toBe(true);
  for (const segment of [0, 1, 7, 50, 333]) expect(segmentOnTen(fine, segment)).toBe(false);
  expect(major.geometry.getAttribute("position").count).toBeLessThan(fine.geometry.getAttribute("position").count / 3);
  layerHooks(layer).setPointer!([0, 1, 0]);
  expect([fine, major, horizon].map((lines) => lines.visible)).toEqual([true, true, true]);
  const children = [...layer.children], geometries = [fine, major, horizon].map((lines) => lines.geometry);
  layerHooks(layer).setSquarePixels!(3);                         // a far camera: a square 3 pixels wide
  expect([strengthOf(fine), strengthOf(major), strengthOf(horizon)]).toEqual([0, 1, 1]);
  layerHooks(layer).setSquarePixels!(11);
  expect(strengthOf(fine)).toBeGreaterThan(0);
  expect(strengthOf(fine)).toBeLessThan(1);
  layerHooks(layer).setSquarePixels!(20);                        // near
  expect([strengthOf(fine), strengthOf(major), strengthOf(horizon)]).toEqual([1, 1, 1]);
  expect([(major.material as THREE.ShaderMaterial).uniforms.lineOpacity.value, (fine.material as THREE.ShaderMaterial).uniforms.lineOpacity.value]).toEqual([0.3, 0.3]);
  expect(layer.children).toEqual(children);                      // uniforms only
  expect([fine, major, horizon].map((lines) => lines.geometry)).toEqual(geometries);
});

test("the spotlight is full within 12 degrees of the pointed direction and gone at 25, measured between directions from the eye", () => {
  setBandColourTokens();
  const uniforms = ((named(viewBandLayer([], BAND, 0, { spotlight: true }), "band_grid") as THREE.LineSegments).material as THREE.ShaderMaterial).uniforms;
  expect(uniforms.fullCos.value).toBeCloseTo(Math.cos((12 * Math.PI) / 180), 9);
  expect(uniforms.goneCos.value).toBeCloseTo(Math.cos((25 * Math.PI) / 180), 9);
});

test("the grid's lines lie on the wall, each end carrying its direction from the eye; the horizon line at the eye's height", () => {
  setBandColourTokens();
  const layer = viewBandLayer([], BAND, 30, { spotlight: true });
  for (const name of ["band_grid", "band_horizon"]) {
    const lines = named(layer, name) as THREE.LineSegments;
    const directions = lines.geometry.getAttribute("skyDirection");
    cornersOf(lines).forEach((place, index) => {
      if (index % 53 !== 0) return;
      const fromEye = place.clone().sub(new THREE.Vector3(...BAND.eye)).normalize();
      expect(new THREE.Vector3().fromBufferAttribute(directions, index).distanceTo(fromEye)).toBeLessThan(1e-5);
    });
  }
  for (const corner of cornersOf(named(layer, "band_horizon") as THREE.LineSegments)) expect(corner.z).toBeCloseTo(50, 6);
  const grid = cornersOf(named(layer, "band_grid") as THREE.LineSegments);
  for (const corner of grid) expect(Math.hypot(corner.x, corner.y)).toBeCloseTo(100, 3);                 // no floor: no line on a horizontal plane inside
  expect(Math.min(...grid.map((corner) => corner.z))).toBeCloseTo(50 + 100 * tanDeg(-30), 3);
  const material = (named(layer, "band_grid") as THREE.LineSegments).material as THREE.ShaderMaterial;
  expect(material.uniforms.lineColour.value.getHexString()).toBe(new THREE.Color(GREY).getHexString());
  expect([material.transparent, material.depthWrite]).toEqual([true, false]);
});

test("the grey picture covers the wall, reads the cube map by the direction from the eye, and writes no depth", () => {
  setBandColourTokens();
  const skyline = new THREE.CubeTexture();
  const layer = viewBandLayer([SEA], BAND, 30, { spotlight: true, skyline });
  const screen = skylineScreenOf(layer)!;
  const material = screen.material as THREE.ShaderMaterial;
  expect(material.uniforms.skyline.value).toBe(skyline);
  expect([material.side, material.depthWrite]).toEqual([THREE.DoubleSide, false]);
  expect(screen.renderOrder).toBeLessThan(featureMeshes(layer).find((mesh) => mesh !== screen)!.renderOrder);       // drawn before the squares
  const directions = screen.geometry.getAttribute("skyDirection");
  const places = cornersOf(screen);
  places.forEach((place, index) => {
    if (index % 97 !== 0) return;
    const fromEye = place.clone().sub(new THREE.Vector3(...BAND.eye)).normalize();
    expect(new THREE.Vector3().fromBufferAttribute(directions, index).distanceTo(fromEye)).toBeLessThan(1e-5);
  });
  for (const place of places) expect(Math.hypot(place.x, place.y)).toBeCloseTo(100, 3);
  expect(Math.min(...places.map((place) => place.z))).toBeCloseTo(50 + 100 * tanDeg(-30), 3);
  expect(Math.max(...places.map((place) => place.z))).toBeCloseTo(50 + 100 * tanDeg(46), 3);
});

test("the spotlight is light: grid lines at most 0.3, the horizon line 0.5, the grey picture 0.15 and the maximum volume's outline in it 0.35", () => {
  setBandColourTokens();
  const layer = viewBandLayer([], BAND, 0, { spotlight: true, skyline: new THREE.CubeTexture() });
  const uniformsOf = (name: string) => ((named(layer, name) as THREE.Mesh).material as THREE.ShaderMaterial).uniforms;
  expect([uniformsOf("band_grid").lineOpacity.value, uniformsOf("band_horizon").lineOpacity.value]).toEqual([0.3, 0.5]);
  expect([uniformsOf("band_skyline").contextOpacity.value, uniformsOf("band_skyline").outlineOpacity.value]).toEqual([0.15, 0.35]);
});

test("without a grey picture (none given, or taken away while the eye is in a building) the grid still follows the pointer and the wall stays clear", () => {
  setBandColourTokens();
  const withoutPicture = viewBandLayer([], BAND, 0, { spotlight: true, skyline: null });
  layerHooks(withoutPicture).setPointer!([0, 1, 0]);
  expect(spotlitOf(withoutPicture).map((object) => object.visible)).toEqual([true, true, false]);
  const skyline = new THREE.CubeTexture();
  layerHooks(withoutPicture).setSkyline!(skyline);                 // out of the building again
  expect(spotlitOf(withoutPicture).map((object) => object.visible)).toEqual([true, true, true]);
  layerHooks(withoutPicture).setSkyline!(null);
  expect(spotlitOf(withoutPicture).map((object) => object.visible)).toEqual([true, true, false]);
  layerHooks(withoutPicture).setPointer!(null);
  layerHooks(withoutPicture).setSkyline!(skyline);
  expect(spotlitOf(withoutPicture).map((object) => object.visible)).toEqual([false, false, false]);      // still waits for the pointer
});

test("the skyline's grey and outline follow the theme, and replacing the band leaves the cube map to its owner", () => {
  setBandColourTokens();
  const skyline = new THREE.CubeTexture();
  const disposed = vi.fn();
  skyline.addEventListener("dispose", disposed);
  const layer = viewBandLayer([], BAND, 0, { spotlight: true, skyline });
  const uniforms = (skylineScreenOf(layer)!.material as THREE.ShaderMaterial).uniforms;
  expect((uniforms.contextColour.value as THREE.Color).getHexString()).toBe(new THREE.Color(GREY).getHexString());
  layerHooks(layer).applyTheme!("dark");
  expect((uniforms.contextColour.value as THREE.Color).getHexString()).toBe(new THREE.Color("#7d878c").getHexString());
  expect((uniforms.outlineColour.value as THREE.Color).getHexString()).toBe(new THREE.Color("#e6ecee").getHexString());
  expect((((named(layer, "band_grid") as THREE.LineSegments).material as THREE.ShaderMaterial).uniforms.lineColour.value as THREE.Color).getHexString())
    .toBe(new THREE.Color("#7d878c").getHexString());
  disposeLayer(layer);
  expect(disposed).not.toHaveBeenCalled();
});

test("the band's skyline can be replaced in place, and there is no layer of a point looked from", () => {
  setBandColourTokens();
  const [first, second] = [new THREE.CubeTexture(), new THREE.CubeTexture()];
  const band = viewBandLayer([], BAND, 0, { spotlight: true, skyline: first });
  layerHooks(band).setSkyline!(second);
  expect((skylineScreenOf(band)!.material as THREE.ShaderMaterial).uniforms.skyline.value).toBe(second);
  expect(LAYER_NAMES).not.toContain("view_look_from");
});

test("a feature named fainter that is the active one is drawn at the ordinary strength, never above a feature kept in view", () => {
  setBandColourTokens();
  const [sea, hills] = featureMeshes(viewBandLayer([SEA, HILLS], BAND, 0, { spotlight: false, activeId: 2, fainterIds: [2] }));
  expect((hills.material as THREE.Material).opacity).toBeCloseTo((sea.material as THREE.Material).opacity, 6);
});

test("the features named fainter are drawn at about a third of the others' strength", () => {
  setBandColourTokens();
  const [sea, hills] = featureMeshes(viewBandLayer([SEA, HILLS], BAND, 0, { spotlight: false, fainterIds: [2] }));
  const [seaOpacity, hillsOpacity] = [sea, hills].map((mesh) => (mesh.material as THREE.Material).opacity);
  expect(hillsOpacity).toBeCloseTo(seaOpacity / 3, 6);
  expect(quadsOf(hills)).toBe(1);
});

test("the square under the pointer is outlined on the wall, over everything, and its sight line runs from the eye to the wall point of its middle", () => {
  setBandColourTokens();
  const layer = viewPointerLayer(BAND, 0, [45, 15]);          // bearings 90 to 92, altitudes 0 to 2
  const outline = layer.getObjectByName("pointer_square") as THREE.LineLoop;
  const corners = cornersOf(outline);
  expect(corners).toHaveLength(4);
  for (const corner of corners) expect(Math.hypot(corner.x, corner.y)).toBeCloseTo(100, 4);
  expect((outline.material as THREE.Material).depthTest).toBe(false);
  const sight = layer.getObjectByName("pointer_sight_line") as THREE.Line;
  const [start, end] = cornersOf(sight);
  expect(start.toArray()).toEqual([0, 0, 50]);
  const middle: Point3 = [100 * Math.sin((91 * Math.PI) / 180), 100 * Math.cos((91 * Math.PI) / 180), 50 + 100 * tanDeg(1)];
  end.toArray().forEach((value, index) => expect(value).toBeCloseTo(middle[index], 4));
  expect(sight.material).toBeInstanceOf(THREE.LineDashedMaterial);
});

test("the stroke's squares and crosses are on the wall, one quad and one cross a square", () => {
  setBandColourTokens();
  const layer = viewStrokeLayer(BAND, 0, { added: [[100, 0], [100, 13]], colour: "#3d85c6", taken: [[10, 0]] });
  expect(quadsOf(layer.getObjectByName("stroke_added") as THREE.Mesh)).toBe(2);
  const cross = cornersOf(layer.getObjectByName("stroke_taken") as THREE.LineSegments);
  expect(cross).toHaveLength(4);
  for (const corner of cross) expect(Math.hypot(corner.x, corner.y)).toBeCloseTo(100, 4);
});

test("a feature's squares below the horizon are drawn as its others, active or not, in the window or the main view: no dimmed square and no dashed line", () => {
  setBandColourTokens();
  const feature: BandFeature = { ...SEA, squares: [[100, 0], [100, 13], [101, 15]] };      // from -30 degrees up to the horizon and above it
  for (const options of [{ spotlight: false }, { spotlight: false, activeId: 1 }, { spotlight: true, activeId: 1 }]) {
    const layer = viewBandLayer([feature, HILLS], BAND, 0, options);
    expect(quadsOf(named(layer, "view_feature_1") as THREE.Mesh)).toBe(3);
    expect(layer.children.filter((child) => child.name.startsWith("view_")).map((child) => child.name)).toEqual(["view_feature_1", "view_feature_2"]);
    expect(layer.children.some((child) => child instanceof THREE.Line && (child.material instanceof THREE.LineDashedMaterial))).toBe(false);
  }
});

test("a band that starts at the horizon draws its grid and its grey picture from the horizon up, not below", () => {
  setBandColourTokens();
  const level: ViewBand = { ...BAND, bottomDeg: 0 };
  const layer = viewBandLayer([], level, 0, { spotlight: true, skyline: new THREE.CubeTexture() });
  for (const lines of ["band_grid", "band_grid_major"].map((name) => named(layer, name) as THREE.LineSegments)) {
    expect(Math.min(...cornersOf(lines).map((corner) => corner.z))).toBeCloseTo(50, 3);
  }
  const screen = skylineScreenOf(layer)!;
  const positions = screen.geometry.getAttribute("position");
  const heights = Array.from({ length: positions.count }, (_, index) => positions.getZ(index));
  expect(Math.min(...heights)).toBeCloseTo(50, 3);
  expect(Math.max(...heights)).toBeCloseTo(50 + 100 * tanDeg(46), 3);
});

test("the base image is a surrounding layer: a wide image does not set the framing", () => {
  expect(SURROUNDING_LAYERS).toContain("base_image");
  expect(LAYER_NAMES.indexOf("base_image")).toBe(LAYER_NAMES.indexOf("terrain") + 1);
});

// The targets of a Views criterion

const NBSP = " ";
const CRIMSON = "#c0392b";
/** A wall 10 m wide and 4 m high in the plane y = 0, two triangles: its outline is its four sides. */
const wallPart = (name = "Church", file = "church.ply"): ViewTargetPart => ({ name, file, colour: CRIMSON, geometry: new THREE.PlaneGeometry(10, 4).rotateX(Math.PI / 2) });
const unitQuad = (x: number): number[][] => [[x, 0, 0], [x + 1, 0, 0], [x + 1, 0, 1], [x, 0, 1]];
const SHADES: ViewTargetShade[] = [{ name: "Church", file: "church.ply", quads: [unitQuad(0), unitQuad(1), unitQuad(2)], shares: [0.8, null, 0.2] }];
const ray = (origin: Point3, direction: Point3) => ({ origin, direction });
const towardsWall = (x: number, z: number) => ray([x, -5, z], [0, 1, 0]);

test("without results the targets are outlines in the criterion's colour, the edges of each target, and their faces hatched in it", () => {
  setBandColourTokens();
  const layer = viewTargetsLayer([wallPart(), { ...wallPart("Tower"), colour: CRIMSON }], {});
  const lines = layer.children.filter((child): child is THREE.LineSegments => child instanceof THREE.LineSegments);
  expect(lines).toHaveLength(2);
  expect(lines.map((line) => line.geometry.getAttribute("position").count / 2)).toEqual([4, 4]);       // the four sides, not the diagonal
  expect((lines[0].material as THREE.LineBasicMaterial).color.getHexString()).toBe(new THREE.Color(CRIMSON).getHexString());
  const hatches = featureMeshes(layer);
  expect(hatches.map((mesh) => mesh.name)).toEqual(["view_target_hatch_Church", "view_target_hatch_Tower"]);
  const hatch = hatches[0].material as THREE.MeshBasicMaterial;
  expect(hatch.color.getHexString()).toBe(new THREE.Color(CRIMSON).getHexString());
  expect([hatch.side, hatch.depthWrite, hatch.polygonOffsetFactor < 0]).toEqual([THREE.DoubleSide, false, true]);
  expect(isSolidMesh(hatches[0])).toBe(false);
  expect(viewTargetsLayer([], {}).children).toHaveLength(0);
});

test("the hatch keeps only diagonal lines of the face, spaced on the screen, and still dims with its layer", () => {
  const layer = viewTargetsLayer([wallPart()], {});
  const material = featureMeshes(layer)[0].material as THREE.MeshBasicMaterial;
  const shader = { uniforms: {}, vertexShader: "", fragmentShader: "void main() {\n#include <color_fragment>\n#include <opaque_fragment>\n}" };
  material.onBeforeCompile(shader as unknown as THREE.WebGLProgramParametersWithUniforms, {} as THREE.WebGLRenderer);
  expect(shader.fragmentShader).toContain(`mod(gl_FragCoord.x + gl_FragCoord.y, ${HATCH_PERIOD_PIXELS.toFixed(1)}) >= ${HATCH_LINE_PIXELS.toFixed(1)}) discard;`);
  expect(shader.fragmentShader).toContain("layerDesaturation");
  applyLayerAppearance(layer, 0.35, 1);
  expect(material.opacity).toBeCloseTo(0.35);
});

test("pointing at a target before a run says Target and its name; beside it, nothing", () => {
  const layer = viewTargetsLayer([wallPart()], {});
  const hover = layerHooks(layer).hoverLabelAt!;
  expect(hover(towardsWall(1, 0.5))).toBe("View target: Church");
  expect(hover(towardsWall(20, 0.5))).toBeNull();
});

test("with patches, a target with none keeps its outline", () => {
  setBandColourTokens();
  const layer = viewTargetsLayer([wallPart(), wallPart("Tower", "tower.obj")], { shades: SHADES });
  expect(layer.children.filter((child) => child instanceof THREE.LineSegments)).toHaveLength(1);
  expect(layer.children.some((child) => child.name === "view_target_Church")).toBe(true);
  const hover = layerHooks(layer).hoverLabelAt!;
  expect(hover(towardsWall(1, 0.5))).toBe("View target: Tower");
});

test("while a patch carries no file the outlines of all targets are left out, as they were before the sets had files", () => {
  setBandColourTokens();
  const layer = viewTargetsLayer([wallPart(), wallPart("Tower", "tower.obj")], { shades: [{ ...SHADES[0], file: null }] });
  expect(layer.children.filter((child) => child instanceof THREE.LineSegments)).toHaveLength(0);
  expect(layer.children.some((child) => child.name === "view_target_Church")).toBe(true);
});

test("with results each target is drawn as patches on the cividis ramp, one quad a patch, and no outline", () => {
  setBandColourTokens();
  const layer = viewTargetsLayer([wallPart()], { shades: SHADES });
  expect(layer.children.some((child) => child instanceof THREE.LineSegments)).toBe(false);
  const [seen, unseen] = featureMeshes(layer);
  expect(seen.name).toBe("view_target_Church");
  expect(quadsOf(seen)).toBe(2);
  const hex = (colour: string) => new THREE.Color(colour).getHexString();
  expect([quadColour(seen, 0), quadColour(seen, 1)]).toEqual([hex(cividis(0.8)), hex(cividis(0.2))]);
  expect(cornersOf(seen).slice(0, 3).map((corner) => corner.toArray())).toEqual([[0, 0, 0], [1, 0, 0], [1, 0, 1]]);
  const material = seen.material as THREE.MeshBasicMaterial;
  expect([material.side, material.transparent, material.depthWrite]).toEqual([THREE.DoubleSide, true, false]);
  expect(unseen.name).toBe("view_unseen_patches");
});

test("a patch no test point sees on an empty site is one faint patch in the muted tone of the theme, apart from the ramp", () => {
  setBandColourTokens();
  const layer = viewTargetsLayer([wallPart()], { shades: SHADES });
  const [seen, unseen] = featureMeshes(layer);
  expect(quadsOf(unseen)).toBe(1);
  const material = unseen.material as THREE.MeshBasicMaterial;
  expect(material.color.getHexString()).toBe(new THREE.Color(GREY).getHexString());
  expect(material.opacity).toBeLessThan((seen.material as THREE.Material).opacity);
  layerHooks(layer).applyTheme!("dark");
  expect(material.color.getHexString()).toBe(new THREE.Color("#7d878c").getHexString());
  expect(featureMeshes(viewTargetsLayer([wallPart()], { shades: [{ ...SHADES[0], shares: [0.5, 0.5, 0.5] }] })).map((mesh) => mesh.name)).toEqual(["view_target_Church"]);
});

test("with results pointing at a patch says how much of the view on an empty site is still seen there, and a patch nobody sees says so", () => {
  const hover = layerHooks(viewTargetsLayer([wallPart()], { shades: SHADES })).hoverLabelAt!;
  expect(hover(towardsWall(0.5, 0.5))).toBe(`80${NBSP}% of the view across the empty site remains here`);
  expect(hover(towardsWall(1.5, 0.5))).toBe("Not visible from any test point, even on an empty site");
  expect(hover(towardsWall(2.5, 0.5))).toBe(`20${NBSP}% of the view across the empty site remains here`);
  expect(hover(towardsWall(5, 0.5))).toBeNull();
  // A share that rounds up to 100 % never reads 100 % while some of the view is lost
  const nearlyAll = layerHooks(viewTargetsLayer([wallPart()], { shades: [{ ...SHADES[0], shares: [0.996, 1, 0] }] })).hoverLabelAt!;
  expect([nearlyAll(towardsWall(0.5, 0.5)), nearlyAll(towardsWall(1.5, 0.5)), nearlyAll(towardsWall(2.5, 0.5))]).toEqual([
    `99${NBSP}% of the view across the empty site remains here`, `100${NBSP}% of the view across the empty site remains here`,
    `0${NBSP}% of the view across the empty site remains here`]);
});

test("the targets' layer is listed in order after the distant features", () => {
  expect(LAYER_NAMES.indexOf("view_targets")).toBe(LAYER_NAMES.indexOf("view_features") + 1);
});

test("a target no test point sees on an empty site is one faint patch mesh and says so when pointed at", () => {
  setBandColourTokens();
  const layer = viewTargetsLayer([wallPart()], { shades: [{ ...SHADES[0], shares: [null, null, null] }] });
  expect(featureMeshes(layer).map((mesh) => mesh.name)).toEqual(["view_unseen_patches"]);
  expect(quadsOf(featureMeshes(layer)[0])).toBe(3);
  expect(layerHooks(layer).hoverLabelAt!(towardsWall(0.5, 0.5))).toBe("Not visible from any test point, even on an empty site");
});

test("the faint grey of an unused set over the context differs from the cut's grey by at least 40 in R+G+B, in both themes", () => {
  const css = readFileSync("src/theme/tokens.css", "utf8");
  const rgbOf = (name: string): number[] => {
    const hex = new RegExp(`--colour-${name}:\\s*#([0-9a-fA-F]{6})`).exec(css)![1];
    return [0, 2, 4].map((at) => parseInt(hex.slice(at, at + 2), 16));
  };
  const context = rgbOf("context");
  const cut = rgbOf("test-surface-not-counted");
  for (const faintToken of ["test-surface-unused", "test-surface-unused-on-dark"]) {
    const faint = rgbOf(faintToken);
    const blended = faint.map((value, i) => FAINT_SET_OPACITY * value + (1 - FAINT_SET_OPACITY) * context[i]);
    const difference = blended.reduce((sum, value, i) => sum + Math.abs(value - cut[i]), 0);
    expect(difference).toBeGreaterThanOrEqual(40);
  }
});

// The set under the pointer ---------------------------------------------------------------------------------------------------

test("the highlight of a set is its faces in magenta at half strength and its edges over everything", () => {
  setBandColourTokens();
  for (const [name, colour] of [["set-highlight", "#c2187a"], ["set-highlight-on-dark", "#ff4fa3"]]) document.documentElement.style.setProperty(`--colour-${name}`, colour);
  const layer = setHighlightLayer(new THREE.PlaneGeometry(10, 4).rotateX(Math.PI / 2));
  const fill = layer.getObjectByName("set_highlight_fill") as THREE.Mesh<THREE.BufferGeometry, THREE.MeshBasicMaterial>;
  const edges = layer.getObjectByName("set_highlight_edges") as THREE.LineSegments<THREE.BufferGeometry, THREE.LineBasicMaterial>;
  expect(fill.material.color.getHexString()).toBe("c2187a");
  expect(fill.material.opacity).toBe(SET_HIGHLIGHT_OPACITY);
  expect(SET_HIGHLIGHT_OPACITY).toBe(0.5);
  expect([fill.material.polygonOffsetFactor, fill.material.polygonOffsetUnits]).toEqual([-2, -8]);
  expect(fill.material.depthWrite).toBe(false);
  expect(fill.material.side).toBe(THREE.DoubleSide);
  expect(isSolidMesh(fill)).toBe(false);
  expect(edges.material.depthTest).toBe(false);
  expect(edges.renderOrder).toBe(10);
  expect(edges.material.color.getHexString()).toBe("c2187a");
  layerHooks(layer).applyTheme!("dark");
  expect(fill.material.color.getHexString()).toBe("ff4fa3");
  expect(edges.material.color.getHexString()).toBe("ff4fa3");
  layerHooks(layer).applyTheme!("light");
  expect(edges.material.color.getHexString()).toBe("c2187a");
});

test("the highlight's magenta has a token for each viewport", () => {
  const css = readFileSync("src/theme/tokens.css", "utf8");
  const token = (name: string) => new RegExp(`--colour-${name}:\\s*(#[0-9a-fA-F]{6})`).exec(css)?.[1].toLowerCase();
  expect([token("set-highlight"), token("set-highlight-on-dark")]).toEqual(["#c2187a", "#ff4fa3"]);
});

test("set_highlight is a slot of its own, after the square under the pointer", () => {
  expect(LAYER_NAMES).toContain("set_highlight");
  expect(LAYER_NAMES.indexOf("set_highlight")).toBe(LAYER_NAMES.indexOf("view_pointer") + 1);
});

/** Unit squares in the plane y = *y*, from x to x + 1 and z 0 to 1, two triangles each, not indexed, as a joined part is. */
function squaresGeometry(xs: number[], y = 0): THREE.BufferGeometry {
  const positions: number[] = [];
  for (const x of xs) {
    positions.push(x, y, 0, x + 1, y, 0, x + 1, y, 1);
    positions.push(x, y, 0, x + 1, y, 1, x, y, 1);
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  return geometry;
}

test("pointing at a joined part names the set of the triangle met, at the boundary between two sets too", () => {
  const labels = [{ label: "a", triangles: 2 }, { label: "b", triangles: 2 }];
  const hover = layerHooks(testSurfacesLayer([{ name: "daylight", colour: "#4477aa", geometry: squaresGeometry([0, 1]), labels }])).hoverLabelAt!;
  expect([0.5, 0.99, 1.01, 1.5].map((x) => hover(towardsWall(x, 0.5)))).toEqual(["a", "a", "b", "b"]);
  expect(hover(towardsWall(5, 0.5))).toBeNull();
  const unlabelled = layerHooks(testSurfacesLayer([{ name: "daylight", colour: "#4477aa", geometry: squaresGeometry([0, 1]) }])).hoverLabelAt;
  expect(unlabelled?.(towardsWall(0.5, 0.5)) ?? null).toBeNull();
});

test("pointing names the nearer of two parts", () => {
  const layer = testSurfacesLayer([
    { name: "unused", colour: null, faint: true, geometry: squaresGeometry([0], 1), labels: [{ label: "behind", triangles: 2 }] },
    { name: "daylight", colour: "#4477aa", geometry: squaresGeometry([0], 0), labels: [{ label: "in front", triangles: 2 }] },
  ]);
  expect(layerHooks(layer).hoverLabelAt!(towardsWall(0.5, 0.5))).toBe("in front");
});
