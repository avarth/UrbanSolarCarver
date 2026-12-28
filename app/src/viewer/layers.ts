// The layers of the 3D view and how each is drawn (UX 8.2). A builder returns a three.js object whose hooks (layer_hooks.ts) tell the
// scene what it needs: a summary for the accessible name, applyTheme(theme) for colours that follow the viewport theme, and for some
// layers setSeeThrough(on) or hoverLabel(intersection). Every material is made dimmable (out of date: faded and desaturated).
import * as THREE from "three";
import { LineMaterial } from "three/examples/jsm/lines/LineMaterial.js";
import { LineSegments2 } from "three/examples/jsm/lines/LineSegments2.js";
import { LineSegmentsGeometry } from "three/examples/jsm/lines/LineSegmentsGeometry.js";
import type { SkyDome } from "../api_client/client";
import { messages } from "../messages";
import { noBuildTolerance, OPEN_COLUMN, shareOfOpen, type StudyView } from "./study_values";
import { cividis, colourToken, keptScoreRange, storeyColour, sunRamp, type ViewportTheme } from "./colour_scales";
import { studyPaletteColour, type StudyPalette } from "./study_palettes";
import type { CarvedVoxels } from "./carved_by_criterion_decoder";
import { layerHooks, type TestSurfacesCut } from "./layer_hooks";
import type { Point3 } from "./local_origin";
import type { ScorePoints } from "./score_points_decoder";
import { pointOnHemisphere, skyPatchOutline, skyPatchShares, type Hemisphere } from "./sky_dome";
import type { SunPathObjects } from "./sun_path";
import type { SunStudyObjects } from "./sun_study";
import { recolourTextSprite, textSprite, type TextSprite } from "./text_sprite";
import { lookupDirection } from "./skyline";
import { landingOf, squareQuad, type ViewBand } from "./view_band";
import { GRID, squareRanges, type Square } from "./view_squares";

export type LayerName = "max_volume" | "base_volume" | "test_surfaces" | "skipped_surfaces" | "context" | "terrain" | "base_image" | "kept_voxels" | "carved_voxels" | "carved_by_criterion" | "sun_path" |
  "sky_dome" | "view_features" | "view_targets" | "view_stroke" | "view_pointer" | "set_highlight" | "envelope" | "building_massing" | "massing_room" | "massing_received" | "massing_outside" | "study_values" | "inspect_surfaces" | "sun_study";

/** The layers in the order of UX 8.2, which the layers menu and the accessible name follow; then the study of Simulate, the surface
 * orientation of Inspect and the sun path of Simulate's sun tool. */
export const LAYER_NAMES: readonly LayerName[] = ["max_volume", "base_volume", "test_surfaces", "skipped_surfaces", "context", "terrain", "base_image", "kept_voxels", "carved_voxels", "carved_by_criterion",
  "sun_path", "sky_dome", "view_features", "view_targets", "view_stroke", "view_pointer", "set_highlight", "envelope", "building_massing", "massing_room", "massing_received", "massing_outside", "study_values", "inspect_surfaces", "sun_study"];

/** The layers that can reach far beyond the site (a city model, a terrain kilometres wide): the camera frames the rest. */
export const SURROUNDING_LAYERS: readonly LayerName[] = ["context", "terrain", "base_image"];

export type MaxVolumeAppearance = "solid" | "ghost";

const GHOST_OPACITY = 0.15;
const SOFT_EDGE_OPACITY = 0.15;
const DOTTED_EDGE_OPACITY = 0.45;       // the maximum volume above a base height
const GHOST_EDGE_OPACITY = 0.3;
const MAX_VOLUME_FILL_OPACITY = 0.2;    // the see-through solid of the maximum volume in Inputs (newcomer audit 2026-12-17)
const MAX_VOLUME_GHOST_FILL_OPACITY = 0.07;
const SEE_THROUGH_ENVELOPE_OPACITY = 0.3;
const SEE_THROUGH_EDGE_OPACITY = 0.2;
const CARVED_VOXEL_OPACITY = 0.1;
const CARVED_OUTLINE_OPACITY = 0.6;
const MASSING_EDGE_OPACITY = 0.25;
const FEATURE_EDGE_DEGREES = 20;
const CUBES_UP_TO = 300_000;               // more voxels are drawn as square points, which stay interactive up to 1 000 000
const PERIOD_PATH_PIXELS = 3;
const SUN_DISC_SHARE = 0.04;               // of the hemisphere radius
const HOUR_LABEL_PIXELS = 12;
const DASH_SHARE = 0.015;
const SKY_PATCH_GAP_DEGREES = 0.4;
const SKY_PATCH_ROWS = 2;
const SKY_PATCH_DEGREES_PER_COLUMN = 4;
const VERTICAL_TOLERANCE_METRES = 1e-4;
const BAND_OPACITY = 0.35;                 // the squares of a feature: the model behind the near side and the context beyond the wall stay readable
const BAND_ACTIVE_OPACITY = 0.7;           // the feature active in the Distant features section
const BAND_SHADED_OPACITY = 0.7;           // the squares shaded by what is still seen: strong enough for the ramp to read on either viewport
const BAND_UNSEEN_OPACITY = 0.15;          // a square no test point sees on an empty site: faint, so it reads as no value, not as one of the ramp
const BAND_FAINTER_OPACITY = BAND_OPACITY / 3;      // a feature of the project the shown criterion does not keep in view
// The spotlight is a light drawing aid, not a shadow (the author, 2026-11-29): at most these strengths at the pointer
const BAND_GRID_OPACITY = 0.3;             // the grid lines: one pixel, the theme's muted line colour
const BAND_HORIZON_OPACITY = 0.5;
const SPOTLIGHT_FULL_DEG = 12;             // the grid, the horizon line and the grey picture: full within this angle of the pointed direction
const SPOTLIGHT_GONE_DEG = 25;             // and gone beyond this one
const SKYLINE_CONTEXT_OPACITY = 0.15;      // the grey picture of the context and the terrain
const SKYLINE_OUTLINE_OPACITY = 0.35;      // the maximum volume's outline in it
const RADIANS = Math.PI / 180;
const MAJOR_LINE_DEG = 10;                 // every fifth line of the grid: it stays when the fine lines between fade out
const FINE_FULL_PIXELS = 16;               // the fine lines at full strength while a square is this wide on screen or wider
const FINE_GONE_PIXELS = 6;                // and gone at this width or less
const BAND_DASH_SHARE = 0.01;              // of the band's radius: the dashes of the sight line

// Dimming and opacity --------------------------------------------------------------------------------------------------------

const LUMINANCE = "vec3(0.2126, 0.7152, 0.0722)";

/** Gives a material its base opacity and a desaturation uniform the scene drives (layer dimmed or not). */
export function layerMaterial<Material extends THREE.Material>(material: Material, baseOpacity = 1): Material {
  const desaturation = { value: 0 };
  material.userData.baseOpacity = baseOpacity;
  material.userData.desaturation = desaturation;
  material.userData.alwaysTransparent = material.transparent;    // made transparent for its texture or its blending, not its opacity
  material.opacity = baseOpacity;
  material.transparent = material.transparent || baseOpacity < 1;
  material.onBeforeCompile = (shader) => {
    shader.uniforms.layerDesaturation = desaturation;
    let fragment = `uniform float layerDesaturation;\n${shader.fragmentShader}`;
    fragment = fragment.includes("#include <opaque_fragment>")
      ? fragment.replace("#include <opaque_fragment>",
        `outgoingLight = mix(outgoingLight, vec3(dot(outgoingLight, ${LUMINANCE})), layerDesaturation);\n#include <opaque_fragment>`)
      : fragment.replace("#include <color_fragment>",       // the fat line material has no opaque_fragment
        `#include <color_fragment>\ndiffuseColor.rgb = mix(diffuseColor.rgb, vec3(dot(diffuseColor.rgb, ${LUMINANCE})), layerDesaturation);`);
    shader.fragmentShader = fragment;
  };
  return material;
}

function materialsOf(object: THREE.Object3D): THREE.Material[] {
  const materials: THREE.Material[] = [];
  object.traverse((child) => {
    const material = (child as THREE.Mesh).material;
    if (material) materials.push(...(Array.isArray(material) ? material : [material]));
  });
  return materials;
}

/** Sets each material's opacity to its base opacity times *opacityFactor*, and its desaturation (0 to 1). */
export function applyLayerAppearance(object: THREE.Object3D, opacityFactor: number, desaturation: number): void {
  for (const material of materialsOf(object)) {
    if (material.userData.baseOpacity === undefined) continue;
    material.opacity = material.userData.baseOpacity * opacityFactor;
    const transparent = material.opacity < 1 || material.userData.alwaysTransparent === true;
    if (material.transparent !== transparent) {
      material.transparent = transparent;
      material.needsUpdate = true;
    }
    material.userData.desaturation.value = desaturation;
  }
}

/**
 * How a dimmed (out of date) layer is drawn: [opacity factor, desaturation]. Most layers fade to a grey at 35 %. A study's values
 * turn full grey and stay opaque, so the test surfaces under them do not show through (user, 2026-10-28: grey at 35 % read as colours
 * that had not followed the range; user, 2026-11-07: colours muted part of the way read as nuance, not as out of date).
 */
export function dimmedAppearance(name: LayerName): [number, number] {
  return name === "study_values" ? [1, 1] : [0.35, 1];
}

export function disposeLayer(object: THREE.Object3D): void {
  object.traverse((child) => {
    (child as THREE.Mesh).geometry?.dispose();
    if (child instanceof THREE.InstancedMesh) child.dispose();
  });
  for (const material of materialsOf(object)) {
    (material as THREE.MeshBasicMaterial).map?.dispose();
    material.dispose();
  }
}

// Solids ---------------------------------------------------------------------------------------------------------------------

/** Solids are pushed back a little in depth so their edge lines draw over them; *pullForward* draws them in front instead. */
function solidMaterial(colour: string, baseOpacity: number, side: THREE.Side = THREE.FrontSide, pullForward = false): THREE.MeshLambertMaterial {
  const [polygonOffsetFactor, polygonOffsetUnits] = pullForward ? [-2, -8] : [1, 1];
  const material = layerMaterial(new THREE.MeshLambertMaterial({ color: colour, flatShading: true, side, polygonOffset: true, polygonOffsetFactor, polygonOffsetUnits }), baseOpacity);
  material.depthWrite = baseOpacity >= 1;
  return material;
}

function edgeLines(geometry: THREE.BufferGeometry, colour: string, baseOpacity: number): THREE.LineSegments {
  const material = layerMaterial(new THREE.LineBasicMaterial({ color: colour, transparent: true, depthWrite: false }), baseOpacity);
  return new THREE.LineSegments(new THREE.EdgesGeometry(geometry, FEATURE_EDGE_DEGREES), material);
}

function inkColour(theme: ViewportTheme): string {
  return colourToken(theme === "dark" ? "ink-on-dark" : "ink");
}

function solidWithEdges(geometry: THREE.BufferGeometry, bodyOpacity: number, edgeOpacity: number): { group: THREE.Group; body: THREE.Mesh; edges: THREE.LineSegments } {
  const body = new THREE.Mesh(geometry, solidMaterial(colourToken("panel"), bodyOpacity, THREE.DoubleSide));
  const edges = edgeLines(geometry, colourToken("ink"), edgeOpacity);
  const group = new THREE.Group();
  group.add(body, edges);
  layerHooks(group).applyTheme = (theme: ViewportTheme) => (edges.material as THREE.LineBasicMaterial).color.set(inkColour(theme));
  return { group, body, edges };
}

/** Dotted feature edges: the maximum volume above a base height. */
function dottedEdges(geometry: THREE.BufferGeometry, colour: string, baseOpacity: number): THREE.LineSegments {
  const material = layerMaterial(new THREE.LineDashedMaterial({ color: colour, transparent: true, depthWrite: false, dashSize: 0.6, gapSize: 0.6 }),
                                 baseOpacity);
  const lines = new THREE.LineSegments(new THREE.EdgesGeometry(geometry, FEATURE_EDGE_DEGREES), material);
  lines.computeLineDistances();
  return lines;
}

/**
 * The maximum volume: a light see-through solid under dotted edges, both fainter in the later steps (user, 2026-11-08; the solid
 * from the newcomer audit of 2026-12-17, so the volume to carve reads as a mass and not only as lines). The solid is in the ink of the theme, as the edges, so it reads on both backgrounds; it writes no depth,
 * so the voxels inside it still draw, and casts no shadow in the sun tool. The opaque solid is the base volume's layer
 * (baseVolumeLayer, design/base-height.md).
 */
export function maxVolumeLayer(geometry: THREE.BufferGeometry, appearance: MaxVolumeAppearance): THREE.Object3D {
  const ghost = appearance === "ghost";
  const lines = dottedEdges(geometry, colourToken("ink"), ghost ? GHOST_EDGE_OPACITY : DOTTED_EDGE_OPACITY);
  const fill = new THREE.Mesh(geometry, solidMaterial(colourToken("ink"), ghost ? MAX_VOLUME_GHOST_FILL_OPACITY : MAX_VOLUME_FILL_OPACITY, THREE.DoubleSide));
  fill.userData.castsNoShadow = true;
  const group = new THREE.Group();
  group.add(fill, lines);
  layerHooks(group).applyTheme = (theme: ViewportTheme) => {
    (lines.material as THREE.LineDashedMaterial).color.set(inkColour(theme));
    (fill.material as THREE.MeshLambertMaterial).color.set(inkColour(theme));     // the ink of the theme reads on its background
  };
  return group;
}

/** The part of the maximum volume below the base heights: the light solid of the maximum volume, or its ghost in later steps. */
export function baseVolumeLayer(geometry: THREE.BufferGeometry, appearance: MaxVolumeAppearance): THREE.Object3D {
  const ghost = appearance === "ghost";
  return solidWithEdges(geometry, ghost ? GHOST_OPACITY : 1, ghost ? GHOST_EDGE_OPACITY : SOFT_EDGE_OPACITY).group;
}

/** A surface set joined in a part: the text that names it at the pointer, and how many triangles of the part are its own. */
export interface SetLabel {
  label: string;
  triangles: number;
}

/** The test surfaces of one criterion (*name* is its id): their *colour* ("#RRGGBB"), or null for the accent colour. */
export interface TestSurfacesPart {
  name: string;
  colour: string | null;
  geometry: THREE.BufferGeometry;
  /** A set the criterion does not use: drawn in grey at FAINT_SET_OPACITY, behind the filled parts, and casting no shadow. */
  faint?: boolean;
  /** The sets joined in *geometry*, in the order they were joined, so that pointing at a triangle names its set. */
  labels?: readonly SetLabel[];
}

/** The opacity of a faint part of the test surfaces layer. */
export const FAINT_SET_OPACITY = 0.55;
const FAINT_RENDER_ORDER = -1;       // below the filled parts (0), so they draw over it where the two lie on one face

/**
 * The test surfaces, one mesh per part at full strength in the part's colour. A part without a colour takes the accent colour, a
 * lighter blue on the dark viewport; a criterion's colour does not change with the theme. They usually lie on a context facade or
 * on the maximum volume, so they are pulled forward in depth to draw over that face instead of flickering through it.
 * One part can be cut at a height (cutAt, a view criterion counting its test points from a height): the part's mesh is clipped to keep
 * what is at and above the plane, and a grey twin sharing its geometry, made at its first cut, is clipped to keep what is below. Moving
 * the cut moves the two planes and draws again, with no new geometry, so it follows a slider as it is dragged. A faint part is neither
 * cut nor given a twin, and it follows the theme with its own grey.
 * The hook hoverLabelAt names the set of the triangle a ray meets first, among the parts that carry labels.
 */
export function testSurfacesLayer(parts: readonly TestSurfacesPart[]): THREE.Object3D {
  const layer = new THREE.Group();
  const accentMaterials: THREE.MeshLambertMaterial[] = [];
  const above = new THREE.Plane(new THREE.Vector3(0, 0, 1), 0);       // keeps z >= the cut
  const below = new THREE.Plane(new THREE.Vector3(0, 0, -1), 0);      // keeps z <= the cut
  type Surfaces = THREE.Mesh<THREE.BufferGeometry, THREE.MeshLambertMaterial>;
  const cuttable: { name: string; surfaces: Surfaces; notCounted: Surfaces | null }[] = [];
  const faintMaterials: THREE.MeshLambertMaterial[] = [];
  const labelled: { mesh: THREE.Mesh; labels: readonly SetLabel[] }[] = [];
  for (const { name, colour, geometry, faint, labels } of parts) {
    if (faint === true) {
      const material = solidMaterial(colourToken("test-surface-unused"), FAINT_SET_OPACITY, THREE.DoubleSide, true);
      // A see-through part is drawn after the opaque ones, whatever its renderOrder, so only depth keeps it under a used set on the same
      // face: its pull toward the camera is half that of a used part, still in front of the context, which has none.
      material.polygonOffsetFactor = -1;
      material.polygonOffsetUnits = -4;
      const mesh = new THREE.Mesh(geometry, material);
      mesh.name = name;
      mesh.renderOrder = FAINT_RENDER_ORDER;
      mesh.userData.castsNoShadow = true;
      faintMaterials.push(material);
      layer.add(mesh);
      if (labels !== undefined) labelled.push({ mesh, labels });
      continue;
    }
    const material = solidMaterial(colour ?? colourToken("accent"), 1, THREE.DoubleSide, true);
    const surfaces = new THREE.Mesh(geometry, material);
    surfaces.name = name;
    if (colour === null) accentMaterials.push(material);
    cuttable.push({ name, surfaces, notCounted: null });
    layer.add(surfaces);
    if (labels !== undefined) labelled.push({ mesh: surfaces, labels });
  }
  // The grey twin of a part, drawn as the part is (dimmed with it when the layer is out of date).
  const notCountedTwin = (surfaces: Surfaces): Surfaces => {
    const material = solidMaterial(colourToken("test-surface-not-counted"), 1, THREE.DoubleSide, true);
    material.clippingPlanes = [below];
    material.opacity = surfaces.material.opacity;
    material.transparent = surfaces.material.transparent;
    material.userData.desaturation.value = surfaces.material.userData.desaturation.value;
    const twin = new THREE.Mesh(surfaces.geometry, material);
    layer.add(twin);
    return twin;
  };
  const hooks = layerHooks(layer);
  hooks.applyTheme = (theme: ViewportTheme) => {
    accentMaterials.forEach((material) => material.color.set(colourToken(theme === "dark" ? "test-surface-on-dark" : "accent")));
    faintMaterials.forEach((material) => material.color.set(colourToken(theme === "dark" ? "test-surface-unused-on-dark" : "test-surface-unused")));
  };
  hooks.cutAt = (cut: TestSurfacesCut | null) => {
    above.constant = cut === null ? 0 : -cut.z;
    below.constant = cut === null ? 0 : cut.z;
    for (const part of cuttable) {
      const isCut = cut !== null && cut.part === part.name;
      part.surfaces.material.clippingPlanes = isCut ? [above] : null;
      if (isCut && part.notCounted === null) part.notCounted = notCountedTwin(part.surfaces);
      if (part.notCounted !== null) part.notCounted.visible = isCut;
    }
  };
  hooks.hoverLabelAt = ({ origin, direction }, far = Infinity) => {
    const raycaster = new THREE.Raycaster(new THREE.Vector3(...origin), new THREE.Vector3(...direction).normalize(), 0, far);
    const hit = raycaster.intersectObjects(labelled.map(({ mesh }) => mesh), false)[0];
    if (hit === undefined) return null;
    const { labels } = labelled.find(({ mesh }) => mesh === hit.object)!;
    return labelOfTriangle(labels, Math.floor(hit.faceIndex ?? 0));
  };
  return layer;
}

/** The label of the set that owns *triangle* of a joined part: the sets' triangles follow one another in the order of *labels*. */
function labelOfTriangle(labels: readonly SetLabel[], triangle: number): string | null {
  let end = 0;
  for (const { label, triangles } of labels) {
    end += triangles;
    if (triangle < end) return label;
  }
  return null;
}

/** How far along *ray* the nearest mesh of *objects* lies (metres); Infinity when the ray meets none. */
export function nearestMeshDistance(objects: readonly THREE.Object3D[], { origin, direction }: { origin: Point3; direction: Point3 }): number {
  const raycaster = new THREE.Raycaster(new THREE.Vector3(...origin), new THREE.Vector3(...direction).normalize());
  const hit = raycaster.intersectObjects([...objects], true).find((intersection) => intersection.object instanceof THREE.Mesh);
  return hit?.distance ?? Infinity;
}

/** The opacity of the faces of the set whose row is pointed at. */
export const SET_HIGHLIGHT_OPACITY = 0.5;

/** The magenta of the set whose row is pointed at, for *theme*. */
function setHighlightColour(theme: ViewportTheme): string {
  return colourToken(theme === "dark" ? "set-highlight-on-dark" : "set-highlight");
}

/**
 * The surface set whose row is pointed at in a list: its faces in magenta at SET_HIGHLIGHT_OPACITY, pulled in front as the test
 * surfaces are, and its feature edges in magenta over everything, so the set shows behind a building too. It casts no shadow.
 */
export function setHighlightLayer(geometry: THREE.BufferGeometry): THREE.Object3D {
  const layer = new THREE.Group();
  const fillMaterial = layerMaterial(new THREE.MeshBasicMaterial({ color: setHighlightColour("light"), side: THREE.DoubleSide, depthWrite: false,
                                                                   polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -8 }), SET_HIGHLIGHT_OPACITY);
  const fill = new THREE.Mesh(geometry, fillMaterial);
  fill.name = "set_highlight_fill";
  fill.userData.castsNoShadow = true;
  const edgeMaterial = layerMaterial(new THREE.LineBasicMaterial({ color: setHighlightColour("light"), depthTest: false, depthWrite: false, transparent: true }));
  const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geometry, FEATURE_EDGE_DEGREES), edgeMaterial);
  edges.name = "set_highlight_edges";
  edges.renderOrder = 10;                   // over the test surfaces, the context and the volumes
  layer.add(fill, edges);
  layerHooks(layer).applyTheme = (theme: ViewportTheme) => {
    fillMaterial.color.set(setHighlightColour(theme));
    edgeMaterial.color.set(setHighlightColour(theme));
  };
  return layer;
}

/** The test surfaces a run left out: flat over the test surfaces (polygon offset), in the colour the app gives a problem. */
export function skippedSurfacesLayer(surfaces: readonly { vertices: number[][] }[], origin: Point3): THREE.Object3D {
  const positions = new Float32Array(surfaces.flatMap(({ vertices }) => vertices.flatMap(([x, y, z]) => [x - origin[0], y - origin[1], z - origin[2]])));
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));
  geometry.computeVertexNormals();
  const material = solidMaterial(colourToken("error"), 1, THREE.DoubleSide, true);
  material.polygonOffset = true;
  material.polygonOffsetFactor = -2;
  material.polygonOffsetUnits = -2;
  const layer = new THREE.Mesh(geometry, material);
  layerHooks(layer).summary = messages.skippedSurfaceCount(surfaces.length);
  return layer;
}

/** The existing surroundings: neutral grey massing with soft edges. */
export function contextLayer(geometry: THREE.BufferGeometry): THREE.Object3D {
  const body = new THREE.Mesh(geometry, solidMaterial(colourToken("context"), 1, THREE.DoubleSide));
  const edges = edgeLines(geometry, colourToken("ink"), SOFT_EDGE_OPACITY);
  const group = new THREE.Group();
  group.add(body, edges);
  layerHooks(group).applyTheme = (theme: ViewportTheme) => (edges.material as THREE.LineBasicMaterial).color.set(inkColour(theme));
  return group;
}

/** The terrain: a ground surface, without edges (a terrain mesh has many). */
export function terrainLayer(geometry: THREE.BufferGeometry): THREE.Object3D {
  return new THREE.Mesh(geometry, solidMaterial(colourToken("terrain"), 1, THREE.DoubleSide));
}

/** The carved envelope: a light solid with soft edges, or translucent white while the building massing is shown inside it. */
export function envelopeLayer(geometry: THREE.BufferGeometry): THREE.Object3D {
  const { group, body, edges } = solidWithEdges(geometry, 1, SOFT_EDGE_OPACITY);
  layerHooks(group).setSeeThrough = (seeThrough: boolean) => {
    const bodyMaterial = body.material as THREE.Material;
    bodyMaterial.userData.baseOpacity = seeThrough ? SEE_THROUGH_ENVELOPE_OPACITY : 1;
    bodyMaterial.depthWrite = !seeThrough;
    (edges.material as THREE.Material).userData.baseOpacity = seeThrough ? SEE_THROUGH_EDGE_OPACITY : SOFT_EDGE_OPACITY;
  };
  return group;
}

/** The storey index of a building massing part named "floor_<n>_plate_<m>" by the engine; null for another name. */
export function storeyOfPart(partName: string): number | null {
  const match = /^floor_(\d+)/.exec(partName);
  return match ? Number(match[1]) : null;
}

/** The building massing, one colour per storey on the light-to-slate ramp, the storey number on hover. */
export function buildingMassingLayer(geometry: THREE.BufferGeometry): THREE.Object3D {
  const partNames: string[] = geometry.userData.partNames ?? [];
  const partStoreys = partNames.map((name) => storeyOfPart(name) ?? 0);
  const storeyCount = partStoreys.length ? Math.max(...partStoreys) + 1 : 0;
  geometry.groups.forEach((group, partIndex) => { group.materialIndex = partStoreys[partIndex] ?? 0; });
  if (!geometry.groups.length) geometry.addGroup(0, Infinity, 0);
  const materials = Array.from({ length: storeyCount }, (_, storey) => solidMaterial(storeyColour(storey, storeyCount), 1));
  const body = new THREE.Mesh(geometry, materials);
  const edges = edgeLines(geometry, colourToken("ink"), MASSING_EDGE_OPACITY);
  const massing = new THREE.Group();
  massing.add(body, edges);
  layerHooks(massing).applyTheme = (theme: ViewportTheme) => (edges.material as THREE.LineBasicMaterial).color.set(inkColour(theme));
  layerHooks(massing).summary = messages.storeyCount(storeyCount);
  layerHooks(massing).storeyCount = storeyCount;
  layerHooks(massing).hoverLabel = (intersection: THREE.Intersection) =>
    intersection.object === body && intersection.face ? messages.storeyLabel(intersection.face.materialIndex + 1) : null;
  return massing;
}

/** The part of the form FAR asks that lies outside the carved envelope (Develop): see-through in the error colour, with its edges. */
export function massingOutsideLayer(geometry: THREE.BufferGeometry): THREE.Object3D {
  return seeThroughModules(geometry, () => colourToken("error"), 0.2, 0.7);
}

/** The room the carved envelope leaves around the form (Develop): its unused modules, faint in the ready colour, with their edges. */
export function massingRoomLayer(geometry: THREE.BufferGeometry): THREE.Object3D {
  return seeThroughModules(geometry, () => colourToken("ready"), 0.3, 0.8);
}

/** The floors a site receives from sites short of FAR (Develop, a transfer between sites): see-through in the received colour. */
export function massingReceivedLayer(geometry: THREE.BufferGeometry): THREE.Object3D {
  return seeThroughModules(geometry, () => colourToken("received"), 0.45, 0.9);
}

/** *colour* reads the layer's colour token (again on a change of theme). */
function seeThroughModules(geometry: THREE.BufferGeometry, colour: () => string, opacity: number, edgeOpacity: number): THREE.Object3D {
  const body = new THREE.Mesh(geometry, solidMaterial(colour(), opacity, THREE.DoubleSide));
  const edges = edgeLines(geometry, colour(), edgeOpacity);
  const group = new THREE.Group();
  group.add(body, edges);
  layerHooks(group).applyTheme = () => {
    (body.material as THREE.MeshLambertMaterial).color.set(colour());
    (edges.material as THREE.LineBasicMaterial).color.set(colour());
  };
  return group;
}

// Voxels ---------------------------------------------------------------------------------------------------------------------

export interface VoxelSet {
  centres: Float32Array;      // x, y, z per voxel, local coordinates
  scores: Float32Array;       // the value each voxel is coloured by (keptVoxelColouring)
}

/** What the kept voxels are coloured by: a value per score point, and the range of the ramp or null for one colour, the ramp's low end. */
export interface KeptVoxelColouring {
  values: Float32Array;
  range: [number, number] | null;
}

/**
 * Under the rule Whole view (view_from_height; *heightM*, the height asked for): the values compared with the cutoff, the height of the highest test
 * point each voxel blocks, over 0 to the height; a voxel that blocks none (-1, or minus infinity in a kept volume) takes the low end. One
 * colour (no range) when the height is 0 or no kept voxel blocks a test point. Otherwise (*heightM* null): the raw scores over 0 to the cutoff.
 */
export function keptVoxelColouring(points: ScorePoints, cutoff: number, heightM: number | null): KeptVoxelColouring {
  if (heightM === null) return { values: points.scores, range: keptScoreRange(cutoff) };
  const compared = points.comparedScores;
  const keptBlocksAPoint = compared !== null && compared.some((value, point) => (points.kept === null || points.kept[point] === 1) && value >= 0);
  return { values: compared ?? points.scores, range: heightM > 0 && keptBlocksAPoint ? [0, heightM] : null };
}

/**
 * The score points split by the mask into kept and carved voxels; without a mask (no carving yet) all are drawn as kept. Each voxel carries
 * its value of *values* (the raw scores unless given).
 */
export function splitScorePoints(points: ScorePoints, centres: Float32Array, values: Float32Array = points.scores): { kept: VoxelSet; carved: VoxelSet } {
  const keptFlags = points.kept;
  const keptCount = keptFlags ? keptFlags.reduce((count, flag) => count + (flag ? 1 : 0), 0) : points.scores.length;
  const kept = { centres: new Float32Array(keptCount * 3), scores: new Float32Array(keptCount) };
  const carved = { centres: new Float32Array((points.scores.length - keptCount) * 3), scores: new Float32Array(points.scores.length - keptCount) };
  let keptIndex = 0, carvedIndex = 0;
  for (let point = 0; point < points.scores.length; point++) {
    const target = !keptFlags || keptFlags[point] ? kept : carved;
    const index = target === kept ? keptIndex++ : carvedIndex++;
    target.scores[index] = values[point];
    target.centres.set(centres.subarray(point * 3, point * 3 + 3), index * 3);
  }
  return { kept, carved };
}

/** For a point of the ground, the top of the highest kept voxel in the grid columns within half a voxel of it (grid bottom without one). */
export function keptColumnTops(points: ScorePoints, origin: Point3): (x: number, y: number) => number {
  const { shape: [columnCount, rowCount, layerCount], voxel_size: size } = points.header;
  const corner = [0, 1, 2].map((axis) => points.header.origin[axis] - origin[axis]);
  const topLayers = new Map<number, number>();          // column i * rowCount + j -> number of layers up to its highest kept voxel
  points.indices.forEach((flatIndex, point) => {
    if (points.kept && !points.kept[point]) return;
    const column = Math.floor(flatIndex / layerCount);
    topLayers.set(column, Math.max(topLayers.get(column) ?? 0, (flatIndex % layerCount) + 1));
  });
  return (x, y) => {
    let layers = 0;
    const iRange = [Math.floor((x - corner[0]) / size - 0.5), Math.floor((x - corner[0]) / size + 0.5)];
    const jRange = [Math.floor((y - corner[1]) / size - 0.5), Math.floor((y - corner[1]) / size + 0.5)];
    for (let i = Math.max(0, iRange[0]); i <= Math.min(columnCount - 1, iRange[1]); i++)
      for (let j = Math.max(0, jRange[0]); j <= Math.min(rowCount - 1, jRange[1]); j++) layers = Math.max(layers, topLayers.get(i * rowCount + j) ?? 0);
    return corner[2] + layers * size;
  };
}

/** The maximum volume's feature edges, and the outward horizontal normal of each vertical one (0, 0 for the others). */
export interface VolumeOutline {
  segments: Float32Array;           // pairs of points
  outwardNormals: Float32Array;     // nx, ny per segment
}

function isVertical(ax: number, ay: number, bx: number, by: number): boolean {
  return Math.abs(ax - bx) < VERTICAL_TOLERANCE_METRES && Math.abs(ay - by) < VERTICAL_TOLERANCE_METRES;
}

function pointKey(point: THREE.Vector3): string {
  return `${point.x.toFixed(4)},${point.y.toFixed(4)},${point.z.toFixed(4)}`;
}

function edgeKey(first: THREE.Vector3, second: THREE.Vector3): string {
  const [a, b] = [pointKey(first), pointKey(second)].sort();
  return `${a}|${b}`;
}

/** The feature edges of the maximum volume; a vertical edge's outward normal is the sum of the horizontal normals of the faces beside it. */
export function volumeOutline(geometry: THREE.BufferGeometry): VolumeOutline {
  const positions = geometry.getAttribute("position");
  const index = geometry.index;
  const cornerCount = index ? index.count : positions.count;
  const horizontalNormals = new Map<string, [number, number]>();
  const corners = [new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3()];
  const faceNormal = new THREE.Vector3();
  for (let first = 0; first + 2 < cornerCount; first += 3) {
    corners.forEach((corner, offset) => corner.fromBufferAttribute(positions, index ? index.getX(first + offset) : first + offset));
    THREE.Triangle.getNormal(corners[0], corners[1], corners[2], faceNormal);
    for (let side = 0; side < 3; side++) {
      const [a, b] = [corners[side], corners[(side + 1) % 3]];
      if (!isVertical(a.x, a.y, b.x, b.y)) continue;
      const key = edgeKey(a, b);
      const sum = horizontalNormals.get(key) ?? [0, 0];
      horizontalNormals.set(key, [sum[0] + faceNormal.x, sum[1] + faceNormal.y]);
    }
  }
  const edges = new THREE.EdgesGeometry(geometry, FEATURE_EDGE_DEGREES);
  const segments = Float32Array.from(edges.getAttribute("position").array);
  edges.dispose();
  const outwardNormals = new Float32Array((segments.length / 6) * 2);
  const [a, b] = [new THREE.Vector3(), new THREE.Vector3()];
  for (let segment = 0; segment < segments.length / 6; segment++) {
    a.fromArray(segments, segment * 6);
    b.fromArray(segments, segment * 6 + 3);
    if (!isVertical(a.x, a.y, b.x, b.y)) continue;
    const [nx, ny] = horizontalNormals.get(edgeKey(a, b)) ?? [0, 0];
    const length = Math.hypot(nx, ny) || 1;
    outwardNormals.set([nx / length, ny / length], segment * 2);
  }
  return { segments, outwardNormals };
}

/**
 * The parts of the maximum volume's edges drawn over the carved voxels (UX 8.2): its top edges, at its highest z, and the
 * vertical edges that face the camera (outward normal toward it), from the kept top up. Bottom edges and the vertical edges at
 * the back are left out: above the kept voxels nothing hides them.
 */
export function carvedOutlineSegments(outline: VolumeOutline, keptTopAt: (x: number, y: number) => number, cameraXY: [number, number]): Float32Array {
  const { segments, outwardNormals } = outline;
  let topZ = -Infinity;
  for (let value = 2; value < segments.length; value += 3) topZ = Math.max(topZ, segments[value]);
  const drawn: number[] = [];
  for (let segment = 0; segment < segments.length / 6; segment++) {
    const [ax, ay, az, bx, by, bz] = segments.subarray(segment * 6, segment * 6 + 6);
    if (isVertical(ax, ay, bx, by)) {
      const facesCamera = outwardNormals[segment * 2] * (cameraXY[0] - ax) + outwardNormals[segment * 2 + 1] * (cameraXY[1] - ay) > 0;
      const low = Math.max(Math.min(az, bz), keptTopAt(ax, ay)), high = Math.max(az, bz);
      if (facesCamera && high - low > VERTICAL_TOLERANCE_METRES) drawn.push(ax, ay, low, ax, ay, high);
    } else if (Math.abs(az - topZ) < VERTICAL_TOLERANCE_METRES && Math.abs(bz - topZ) < VERTICAL_TOLERANCE_METRES) {
      drawn.push(ax, ay, az, bx, by, bz);
    }
  }
  return Float32Array.from(drawn);
}

/**
 * The size a points material needs for a point to be as wide on screen as a voxel. With size attenuation three.js draws a point
 * size * (view height / 2) / depth pixels wide, and a voxel spans voxelSize * view height / (2 * depth * tan(fov / 2)) pixels.
 */
export function pointSizeForVoxel(voxelSize: number, fieldOfViewDegrees: number): number {
  return voxelSize / Math.tan((fieldOfViewDegrees * Math.PI) / 360);
}

function voxelObject(centres: Float32Array, voxelSize: number, colours: THREE.Color[] | null, colour: string, baseOpacity: number): THREE.Object3D {
  const count = centres.length / 3;
  if (count > CUBES_UP_TO) {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(centres, 3));
    if (colours) geometry.setAttribute("color", new THREE.Float32BufferAttribute(colours.flatMap((each) => [each.r, each.g, each.b]), 3));
    const material = layerMaterial(new THREE.PointsMaterial({ size: voxelSize, sizeAttenuation: true, vertexColors: colours !== null, color: colours ? "#ffffff" : colour }), baseOpacity);
    material.depthWrite = baseOpacity >= 1;
    const points = new THREE.Points(geometry, material);
    points.onBeforeRender = (_renderer, _scene, camera) => {
      if (camera instanceof THREE.PerspectiveCamera) material.size = pointSizeForVoxel(voxelSize, camera.fov);
    };
    return points;
  }
  const cubes = new THREE.InstancedMesh(new THREE.BoxGeometry(voxelSize, voxelSize, voxelSize), solidMaterial(colours ? "#ffffff" : colour, baseOpacity), count);
  const placement = new THREE.Matrix4();
  for (let voxel = 0; voxel < count; voxel++) {
    cubes.setMatrixAt(voxel, placement.makeTranslation(centres[voxel * 3], centres[voxel * 3 + 1], centres[voxel * 3 + 2]));
    if (colours) cubes.setColorAt(voxel, colours[voxel]);
  }
  cubes.computeBoundingBox();
  cubes.computeBoundingSphere();
  return cubes;
}

const CIVIDIS_COLOURS = Array.from({ length: 256 }, (_, index) => new THREE.Color(cividis((index + 0.5) / 256)));

export interface KeptVoxelsDrawing {
  voxels: VoxelSet;
  voxelSize: number;
  colourRange: [number, number] | null;      // keptVoxelColouring's range; null: every voxel in the ramp's low colour
  voxelCount: number;                 // of the whole grid, before thinning
}

/** The kept voxels coloured by their values with cividis over the colour range, or all in its low colour without one. */
export function keptVoxelsLayer({ voxels, voxelSize, colourRange, voxelCount }: KeptVoxelsDrawing): THREE.Object3D {
  const [low, high] = colourRange ?? [0, 0];
  const span = high > low ? high - low : 1;
  const colours = Array.from(voxels.scores, (score) => (colourRange === null ? CIVIDIS_COLOURS[0]
    : CIVIDIS_COLOURS[Math.min(255, Math.max(0, Math.floor(((score - low) / span) * 256)))]));
  const layer = voxelObject(voxels.centres, voxelSize, colours, "#ffffff", 1);
  layerHooks(layer).summary = messages.voxelCount(voxelCount);
  return layer;
}

export interface CarvedVoxelsDrawing {
  voxels: VoxelSet;
  voxelSize: number;
  voxelCount: number;
  outline: VolumeOutline;             // volumeOutline of the maximum volume
  keptTopAt: (x: number, y: number) => number;      // keptColumnTops of the score points
}

/**
 * The carved voxels in the carved colour at 10 % opacity, with the maximum volume's top edges and front vertical edges above the
 * kept voxels at 60 %. Which vertical edges are in front depends on the camera: the scene calls its followCamera(position).
 */
export function carvedVoxelsLayer({ voxels, voxelSize, voxelCount, outline, keptTopAt }: CarvedVoxelsDrawing): THREE.Object3D {
  const carvedColour = colourToken("carved");
  const layer = new THREE.Group();
  if (voxels.scores.length) layer.add(voxelObject(voxels.centres, voxelSize, null, carvedColour, CARVED_VOXEL_OPACITY));
  // One buffer large enough for every edge; each camera move rewrites it with the edges to draw.
  const outlinePositions = new THREE.BufferAttribute(new Float32Array(outline.segments.length), 3);
  const outlineGeometry = new THREE.BufferGeometry().setAttribute("position", outlinePositions);
  outlineGeometry.boundingSphere = new THREE.Box3().setFromArray(outline.segments).getBoundingSphere(new THREE.Sphere());
  outlineGeometry.setDrawRange(0, 0);
  layerHooks(layer).followCamera = (cameraPosition: THREE.Vector3) => {
    const drawn = carvedOutlineSegments(outline, keptTopAt, [cameraPosition.x, cameraPosition.y]);
    (outlinePositions.array as Float32Array).set(drawn);
    outlinePositions.needsUpdate = true;
    outlineGeometry.setDrawRange(0, drawn.length / 3);
  };
  const outlineMaterial = layerMaterial(new THREE.LineBasicMaterial({ color: carvedColour, depthWrite: false }), CARVED_OUTLINE_OPACITY);
  layer.add(new THREE.LineSegments(outlineGeometry, outlineMaterial));
  layerHooks(layer).summary = messages.voxelCount(voxelCount);
  return layer;
}

export interface CarvedByCriterionDrawing {
  voxels: CarvedVoxels;
  colours: readonly string[];         // the colour of each criterion, in the order of the layer's criterion ids
  voxelSize: number;
}

/** The voxels some criterion removed, each in the colour of the criterion that removed it; one without a colour here is drawn in the carved colour. */
export function carvedByCriterionLayer({ voxels, colours, voxelSize }: CarvedByCriterionDrawing): THREE.Object3D {
  const count = voxels.criterionIndex.length;
  if (count === 0) return new THREE.Group();
  const carvedColour = new THREE.Color(colourToken("carved"));
  const colourOf = colours.map((colour) => new THREE.Color(colour));
  const layer = voxelObject(voxels.centres, voxelSize, Array.from(voxels.criterionIndex, (criterion) => colourOf[criterion] ?? carvedColour), "#ffffff", 1);
  layerHooks(layer).summary = messages.voxelCount(voxels.carvedCount);
  return layer;
}

// The study of Simulate ------------------------------------------------------------------------------------------------------

/** The colour of a view study's points without a value (study_values_decoder leftOut) and of those not marked (StudyView.marked): no
 *  palette's, in either theme. */
export const NO_VALUE_COLOUR = "#8c8c8c";

/** Writes each point's colour into its four corners of *colours*, as studyValuesLayer describes. */
function paintStudyValues(colours: Float32Array, view: StudyView): void {
  const { values: studyValues, column } = view;
  const shown = studyValues.values[column];
  const count = shown.length;
  const paint = (point: number, colour: THREE.Color) => {
    for (let at = point * 12; at < point * 12 + 12; at += 3) {
      colours[at] = colour.r;
      colours[at + 1] = colour.g;
      colours[at + 2] = colour.b;
    }
  };
  // The palette between the two ends of the range; a value beyond an end takes that end's colour.
  const ramp = paletteColours(view.palette);
  const [low, high] = view.range;
  const span = high > low ? high - low : 1;
  const rampAt = (x: number) => ramp[Math.min(255, Math.max(0, Math.floor(((x - low) / span) * 256)))];
  if (view.colourBy === "share") {
    // Each point by its share of its own no-build value, in percent (a point the no-build case gives nothing loses nothing: 100 %).
    const open = studyValues.values[OPEN_COLUMN];
    const tolerance = noBuildTolerance(open);
    for (let point = 0; point < count; point++) paint(point, rampAt(open === undefined ? 100 : 100 * shareOfOpen(shown[point], open[point], tolerance)));
  } else {
    for (let point = 0; point < count; point++) paint(point, rampAt(shown[point]));
  }
  const { leftOut } = studyValues, marked = view.marked ?? undefined;
  if (leftOut !== undefined || marked !== undefined) {
    const grey = new THREE.Color(NO_VALUE_COLOUR);
    for (let point = 0; point < count; point++) if ((leftOut !== undefined && leftOut[point] !== 0) || marked?.[point] === 0) paint(point, grey);
  }
}

const PALETTE_COLOURS = new Map<StudyPalette, THREE.Color[]>();

/** The 256 colours of a study palette as THREE colours, made once per palette. */
function paletteColours(palette: StudyPalette): THREE.Color[] {
  let colours = PALETTE_COLOURS.get(palette);
  if (colours === undefined) {
    colours = Array.from({ length: 256 }, (_, index) => new THREE.Color(studyPaletteColour(palette, (index + 0.5) / 256)));
    PALETTE_COLOURS.set(palette, colours);
  }
  return colours;
}

/**
 * The selected study's test point patches (*corners*: study_values_decoder.patchCorners, four per point), unlit so the colours
 * read as the legend's; they are black until recolour(view) paints them for a view of these points. By value (magma, sky for a view study) or by share (viridis): the palette between the two ends of the colour
 * range, in percent of each point's no-build value or in the study's unit; a value beyond an end takes that end's colour. By change from the maximum
 * volume: the change ramp (viridis) from no change to the largest gain, a loss in the carved colour, a change within the tolerance none. The
 * patches lie on test surfaces, so they are pulled forward in depth as those are. A new range, palette, colouring, Change or geometry
 * shown recolours the same patches; the palettes do not depend on the viewport theme.
 */
export function studyValuesLayer(corners: Float32Array): THREE.Object3D {
  const count = corners.length / 12;
  const colours = new Float32Array(count * 4 * 3);
  // Two triangles per patch, around its corners in order: 0 1 2 and 0 2 3.
  const index = new Uint32Array(count * 6);
  for (let point = 0, at = 0; point < count; point++, at += 6) {
    const first = point * 4;
    index[at] = first;
    index[at + 1] = first + 1;
    index[at + 2] = first + 2;
    index[at + 3] = first;
    index[at + 4] = first + 2;
    index[at + 5] = first + 3;
  }
  const geometry = new THREE.BufferGeometry();
  const positions = new THREE.BufferAttribute(corners, 3);
  const colourAttribute = new THREE.BufferAttribute(colours, 3);
  geometry.setAttribute("position", positions);
  geometry.setAttribute("color", colourAttribute);
  geometry.setIndex(new THREE.BufferAttribute(index, 1));
  // The sphere around the corners' box: one pass over the points where computeBoundingSphere takes two.
  geometry.boundingSphere = new THREE.Box3().setFromBufferAttribute(positions).getBoundingSphere(new THREE.Sphere());
  // Pulled further forward than the test surfaces (-2, -8) the patches lie on: at the same offset the two take turns in stripes.
  const material = layerMaterial(new THREE.MeshBasicMaterial({
    vertexColors: true, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: -3, polygonOffsetUnits: -12,
  }));
  const patches = new THREE.Mesh(geometry, material);
  layerHooks(patches).recolour = (view: StudyView) => {
    paintStudyValues(colours, view);
    colourAttribute.needsUpdate = true;
  };
  layerHooks(patches).summary = messages.studyPointCount(count);
  return patches;
}

// The surface orientation of Inspect ------------------------------------------------------------------------------------------

/** A test surfaces file as Inspect draws it: corners and surface centres already relative to the scene's local origin. */
export interface InspectLayerFile {
  fileName: string;
  corners: Float32Array;               // three corners (x, y, z) per triangle
  surfaceOfTriangle: Uint32Array;      // the surface number of each triangle
  surfaces: { centre: Point3; normal: Point3; area: number; left_out?: string | null }[];
  turned: ReadonlySet<number>;         // the surfaces drawn turned: the winding of their triangles swapped
  facingIntoMass?: ReadonlySet<number>;   // the surfaces Inspect's check found facing into a mass: drawn as the left-out ones
  selected: boolean;                   // the file the Geometries panel has selected; the others are drawn faint
}

const UNSELECTED_FILE_OPACITY = 0.35;
const ARROW_LENGTH_PER_ROOT_METRE = 0.3;        // of the square root of the surface's area
const ARROW_LENGTH_RANGE_METRES: [number, number] = [1, 10];
const ARROW_HEAD_SHARE = 0.25;                   // the barbs' length, of the arrow's
const ARROW_HEAD_SPREAD = 0.4;                   // how far a barb leans out, of its length
const ARROW_SEGMENTS = 5;                        // the shaft and four barbs
const ARROW_LINE_PIXELS = 2;

/** The triangles of the file in the index, those of a turned surface with their last two corners swapped. */
function inspectIndex(file: InspectLayerFile): Uint32Array {
  const count = file.surfaceOfTriangle.length;
  const index = new Uint32Array(count * 3);
  for (let triangle = 0; triangle < count; triangle++) {
    const at = triangle * 3;
    const turned = file.turned.has(file.surfaceOfTriangle[triangle]);
    index[at] = at;
    index[at + 1] = turned ? at + 2 : at + 1;
    index[at + 2] = turned ? at + 1 : at + 2;
  }
  return index;
}

/**
 * The triangles of the surfaces a run leaves out (left_out) or found facing into a mass, whichever way they are wound; null when
 * there are none.
 */
function leftOutIndex(file: InspectLayerFile): Uint32Array | null {
  const triangles: number[] = [];
  file.surfaceOfTriangle.forEach((surface, triangle) => {
    if (file.surfaces[surface]?.left_out || file.facingIntoMass?.has(surface)) triangles.push(triangle * 3, triangle * 3 + 1, triangle * 3 + 2);
  });
  return triangles.length > 0 ? Uint32Array.from(triangles) : null;
}

/** The segments of one arrow from *centre* along *normal* (negated when *turned*), as six numbers per segment appended to *segments*. */
function addArrow(segments: number[], centre: Point3, normal: Point3, area: number, turned: boolean): void {
  const direction = new THREE.Vector3(...normal);
  if (direction.lengthSq() === 0) return;
  direction.normalize();
  if (turned) direction.negate();
  const length = Math.min(ARROW_LENGTH_RANGE_METRES[1], Math.max(ARROW_LENGTH_RANGE_METRES[0], ARROW_LENGTH_PER_ROOT_METRE * Math.sqrt(area)));
  const tail = new THREE.Vector3(...centre);
  const tip = tail.clone().addScaledVector(direction, length);
  // Two directions across the arrow, for four barbs leaning back from the tip: seen from the side or from the end, the head reads.
  const across = Math.abs(direction.z) < 0.9 ? new THREE.Vector3(0, 0, 1) : new THREE.Vector3(1, 0, 0);
  const first = direction.clone().cross(across).normalize();
  const second = direction.clone().cross(first);
  segments.push(...tail.toArray(), ...tip.toArray());
  const headLength = ARROW_HEAD_SHARE * length;
  for (const side of [first, second, first.clone().negate(), second.clone().negate()]) {
    const barb = tip.clone().addScaledVector(direction, -headLength).addScaledVector(side, ARROW_HEAD_SPREAD * headLength);
    segments.push(...tip.toArray(), ...barb.toArray());
  }
}

/**
 * The orientation of test surfaces files in Inspect (UX 8.2): each file is two meshes on one geometry, the front faces in the test
 * surface colour and the back faces in the orange of --colour-surface-back, so which way each surface faces shows at a glance. A
 * surface in *turned* is drawn turned, its triangles wound the other way in the index. A file that is not selected is drawn at 35 %
 * strength. With *arrows*, one arrow per surface runs from its centre along its normal (against it when turned), 0.3 sqrt(area) m
 * long, from 1 m to 10 m; the arrows take no part in picking. On the selected file the surfaces a run leaves out before sampling
 * (not flat, no area) are drawn over both sides in the colour the app gives a problem, a mesh named left-out that takes no clicks,
 * so a click still turns the surface under it. Its fileAndSurfaceOf(intersection) names the file and the
 * surface that a hit on one of the meshes landed on, or null for anything else. Like the test surfaces, the meshes are pulled
 * forward in depth, since they lie on the faces of a context model or of the maximum volume.
 */
export function inspectSurfacesLayer(files: readonly InspectLayerFile[], options: { arrows: boolean }): THREE.Object3D {
  const layer = new THREE.Group();
  const filesOfMeshes = new Map<THREE.Object3D, InspectLayerFile>();
  const fronts: THREE.MeshLambertMaterial[] = [], backs: THREE.MeshLambertMaterial[] = [];
  const arrowMaterials: LineMaterial[] = [];
  let surfaceCount = 0, arrowCount = 0;
  for (const file of files) {
    const opacity = file.selected ? 1 : UNSELECTED_FILE_OPACITY;
    const geometry = new THREE.BufferGeometry();
    const positions = new THREE.BufferAttribute(file.corners, 3);
    geometry.setAttribute("position", positions);
    geometry.setIndex(new THREE.BufferAttribute(inspectIndex(file), 1));
    geometry.boundingSphere = new THREE.Box3().setFromBufferAttribute(positions).getBoundingSphere(new THREE.Sphere());
    const front = solidMaterial(colourToken("accent"), opacity, THREE.FrontSide, true);
    const back = solidMaterial(colourToken("surface-back"), opacity, THREE.BackSide, true);
    fronts.push(front);
    backs.push(back);
    const group = new THREE.Group();
    group.name = file.fileName;
    for (const material of [front, back]) {
      const mesh = new THREE.Mesh(geometry, material);
      filesOfMeshes.set(mesh, file);
      group.add(mesh);
    }
    const leftOut = file.selected ? leftOutIndex(file) : null;
    if (leftOut !== null) {
      const leftOutGeometry = new THREE.BufferGeometry();
      leftOutGeometry.setAttribute("position", positions);
      leftOutGeometry.setIndex(new THREE.BufferAttribute(leftOut, 1));
      leftOutGeometry.boundingSphere = geometry.boundingSphere;
      const material = solidMaterial(colourToken("error"), 1, THREE.DoubleSide, true);
      material.polygonOffsetFactor = -3;            // further forward than the orientation meshes (-2, -8) it covers
      material.polygonOffsetUnits = -12;
      const mesh = new THREE.Mesh(leftOutGeometry, material);
      mesh.name = "left-out";
      mesh.raycast = () => {};
      group.add(mesh);
    }
    surfaceCount += file.surfaces.length;
    if (options.arrows && file.surfaces.length > 0) {
      const segments: number[] = [];
      file.surfaces.forEach(({ centre, normal, area }, surface) => addArrow(segments, centre, normal, area, file.turned.has(surface)));
      const material = layerMaterial(new LineMaterial({ color: colourToken("ink"), linewidth: ARROW_LINE_PIXELS, worldUnits: false }), opacity);
      const arrows = new LineSegments2(new LineSegmentsGeometry().setPositions(segments), material);
      arrows.raycast = () => {};
      arrowMaterials.push(material);
      arrowCount += segments.length / (ARROW_SEGMENTS * 6);
      group.add(arrows);
    }
    layer.add(group);
  }
  layerHooks(layer).summary = messages.inspectSurfaceCount(surfaceCount);
  layerHooks(layer).arrowCount = arrowCount;
  layerHooks(layer).applyTheme = (theme: ViewportTheme) => {
    const dark = theme === "dark";
    fronts.forEach((material) => material.color.set(colourToken(dark ? "test-surface-on-dark" : "accent")));
    backs.forEach((material) => material.color.set(colourToken(dark ? "surface-back-on-dark" : "surface-back")));
    arrowMaterials.forEach((material) => material.color.set(inkColour(theme)));
  };
  layerHooks(layer).fileAndSurfaceOf = (intersection: THREE.Intersection): { fileName: string; surface: number } | null => {
    const file = filesOfMeshes.get(intersection.object);
    const triangle = intersection.faceIndex;
    if (!file || triangle === undefined || triangle === null) return null;
    const surface = file.surfaceOfTriangle[triangle];
    return surface === undefined ? null : { fileName: file.fileName, surface };
  };
  return layer;
}

// Sun path and sky dome ------------------------------------------------------------------------------------------------------

let sunDiscTexture: THREE.CanvasTexture | null = null;

function discTexture(): THREE.CanvasTexture {
  if (sunDiscTexture) return sunDiscTexture;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 64;
  const context = canvas.getContext("2d")!;
  context.fillStyle = "#ffffff";
  context.beginPath();
  context.arc(32, 32, 30, 0, 2 * Math.PI);
  context.fill();
  sunDiscTexture = new THREE.CanvasTexture(canvas);
  return sunDiscTexture;
}

/** The sun path: per day a dashed line for the whole day, a solid 3 px line for the analysis hours, and the hour suns with labels. */
export function sunPathLayer(objects: SunPathObjects, sphere: Hemisphere): THREE.Object3D {
  const sun = colourToken("sun");
  const layer = new THREE.Group();
  for (const line of objects.lines) {
    if (line.kind === "day_path") {
      for (const run of line.runs) {
        const geometry = new THREE.BufferGeometry().setFromPoints(run.map((point) => new THREE.Vector3(...point)));
        const material = layerMaterial(new THREE.LineDashedMaterial({ color: sun, dashSize: DASH_SHARE * sphere.radius, gapSize: DASH_SHARE * sphere.radius }));
        layer.add(new THREE.Line(geometry, material).computeLineDistances());
      }
    } else {
      const pairs = line.runs.flatMap((run) => run.slice(1).flatMap((point, index) => [...run[index], ...point]));
      if (!pairs.length) continue;
      const material = layerMaterial(new LineMaterial({ color: sun, linewidth: PERIOD_PATH_PIXELS, worldUnits: false }));
      layer.add(new LineSegments2(new LineSegmentsGeometry().setPositions(pairs), material));
    }
  }
  const labels: TextSprite[] = [];
  for (const marker of objects.markers) {
    const disc = new THREE.Sprite(layerMaterial(new THREE.SpriteMaterial({ map: discTexture(), color: sun, depthWrite: false })));
    disc.position.set(...marker.position);
    disc.scale.setScalar(SUN_DISC_SHARE * sphere.radius);
    const label = textSprite(marker.label, colourToken("ink"), { pixels: HOUR_LABEL_PIXELS }, [0.5, -0.9]);
    layerMaterial(label.material);
    label.position.set(...marker.position);
    labels.push(label);
    layer.add(disc, label);
  }
  layerHooks(layer).applyTheme = (theme: ViewportTheme) => labels.forEach((label) => recolourTextSprite(label, inkColour(theme)));
  return layer;
}

// Simulate's sun path: the chosen day's arc 3 px wide, the arcs of the equinox and the solstices dashed, the hour lines thin and
// faint, each labelled at its highest point, and the sun at the chosen time as a disc.
const SUN_STUDY_DAY_PIXELS = 3;
const SUN_STUDY_HOUR_LINE_OPACITY = 0.45;

export function sunStudyLayer(objects: SunStudyObjects, sphere: Hemisphere): THREE.Object3D {
  const sun = colourToken("sun");
  const layer = new THREE.Group();
  const polyline = (run: Point3[], material: THREE.LineBasicMaterial) => new THREE.Line(new THREE.BufferGeometry().setFromPoints(run.map((point) => new THREE.Vector3(...point))), material);
  for (const run of objects.keyDays) {
    layer.add(polyline(run, layerMaterial(new THREE.LineDashedMaterial({ color: sun, dashSize: DASH_SHARE * sphere.radius, gapSize: DASH_SHARE * sphere.radius }))).computeLineDistances());
  }
  const labels: TextSprite[] = [];
  for (const line of objects.hourLines) {
    for (const run of line.runs) layer.add(polyline(run, layerMaterial(new THREE.LineBasicMaterial({ color: sun, transparent: true }), SUN_STUDY_HOUR_LINE_OPACITY)));
    const label = textSprite(line.label, colourToken("ink"), { pixels: HOUR_LABEL_PIXELS }, [0.5, -0.4]);
    layerMaterial(label.material);
    label.position.set(...line.labelAt);
    labels.push(label);
    layer.add(label);
  }
  const pairs = objects.day.flatMap((run) => run.slice(1).flatMap((point, index) => [...run[index], ...point]));
  if (pairs.length) layer.add(new LineSegments2(new LineSegmentsGeometry().setPositions(pairs), layerMaterial(new LineMaterial({ color: sun, linewidth: SUN_STUDY_DAY_PIXELS, worldUnits: false }))));
  if (objects.sun) {
    const disc = new THREE.Sprite(layerMaterial(new THREE.SpriteMaterial({ map: discTexture(), color: sun, depthWrite: false })));
    disc.position.set(...objects.sun);
    disc.scale.setScalar(2 * SUN_DISC_SHARE * sphere.radius);
    layer.add(disc);
  }
  layerHooks(layer).applyTheme = (theme: ViewportTheme) => labels.forEach((label) => recolourTextSprite(label, inkColour(theme)));
  return layer;
}

function addSkyPatch(positions: number[], sphere: Hemisphere, altitudeRange: [number, number], azimuthRange: [number, number]): number {
  const [lowAltitude, highAltitude] = [altitudeRange[0] + SKY_PATCH_GAP_DEGREES, Math.min(90, altitudeRange[1] - (altitudeRange[1] < 90 ? SKY_PATCH_GAP_DEGREES : 0))];
  const isCap = azimuthRange[1] - azimuthRange[0] >= 360;
  const [firstAzimuth, lastAzimuth] = isCap ? azimuthRange : [azimuthRange[0] + SKY_PATCH_GAP_DEGREES, azimuthRange[1] - SKY_PATCH_GAP_DEGREES];
  const columns = Math.max(1, Math.ceil((lastAzimuth - firstAzimuth) / SKY_PATCH_DEGREES_PER_COLUMN));
  const corner = (row: number, column: number) =>
    pointOnHemisphere(sphere, lowAltitude + ((highAltitude - lowAltitude) * row) / SKY_PATCH_ROWS, firstAzimuth + ((lastAzimuth - firstAzimuth) * column) / columns);
  const start = positions.length;
  for (let row = 0; row < SKY_PATCH_ROWS; row++) {
    for (let column = 0; column < columns; column++) {
      const [a, b, c, d] = [corner(row, column), corner(row, column + 1), corner(row + 1, column + 1), corner(row + 1, column)];
      positions.push(...a, ...b, ...c, ...a, ...c, ...d);
    }
  }
  return (positions.length - start) / 3;
}

/** The 145 sky patches on the hemisphere, coloured by weight on the sun ramp. */
export function skyDomeLayer(skyDome: SkyDome, sphere: Hemisphere): THREE.Object3D {
  const positions: number[] = [];
  const verticesPerPatch = skyDome.directions.map((direction) => {
    const outline = skyPatchOutline(direction);
    return addSkyPatch(positions, sphere, outline.altitudeRange, outline.azimuthRange);
  });
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  const colourAttribute = new THREE.Float32BufferAttribute(new Float32Array(positions.length), 3);
  geometry.setAttribute("color", colourAttribute);
  const material = layerMaterial(new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide, transparent: true, depthWrite: false }));
  const dome = new THREE.Mesh(geometry, material);
  const shares = skyPatchShares(skyDome.weights);
  layerHooks(dome).summary = messages.skyPatchCount(skyDome.directions.length);
  layerHooks(dome).applyTheme = (theme: ViewportTheme) => {
    const colour = new THREE.Color();
    let vertex = 0;
    shares.forEach((share, patch) => {
      colour.set(sunRamp(share, theme));
      for (let corner = 0; corner < verticesPerPatch[patch]; corner++, vertex++) colourAttribute.setXYZ(vertex, colour.r, colour.g, colour.b);
    });
    colourAttribute.needsUpdate = true;
  };
  return dome;
}

/** A feature as the band draws it: its squares in its colour ("#RRGGBB"). */
export interface BandFeature {
  id: number;
  name: string;
  colour: string;
  squares: Square[];
}

export interface ViewBandOptions {
  /**
   * The painting of the features: besides the squares, the thin grid lines, the horizon line a little stronger and the grey picture of
   * *skyline*, on the whole wall but shown only near the direction the layer's setPointer hook gives, and light. Off: the painted squares
   * alone (the main view).
   */
  spotlight: boolean;
  /** The feature drawn stronger than the others. */
  activeId?: number;
  /** Features drawn at about a third of the others' strength (the main view: those the shown criterion does not keep in view). */
  fainterIds?: readonly number[];
  /**
   * A share (0 to 1) of what is still seen for a square, keyed "column,row": the square takes that share's colour on the cividis ramp,
   * whatever its feature, and is drawn stronger than plain squares; null: no test point sees it on an empty site, and it is drawn faint
   * in the muted tone. A square without a shade keeps its feature's colour.
   */
  shades?: Map<string, number | null>;
  /**
   * With *spotlight*, what the eye sees, as a cube map (skyline.ts), read by the direction each place of the wall stands for: the context
   * and the terrain in grey and the maximum volume's edges in ink, under the squares; null or absent: no grey picture (the painting gives
   * none while the eye is inside a building, where the picture is one grey patch). The layer reads it and does not dispose it.
   */
  skyline?: THREE.CubeTexture | null;
}

/** The positions of the quad (squareQuad) of each of *squares* on the wall, two triangles, six vertices a square (drawn from both sides). */
function squareQuads(band: ViewBand, northDeg: number, squares: readonly Square[]): number[] {
  const positions: number[] = [];
  for (const square of squares) {
    const [a, b, c, d] = squareQuad(band, square, northDeg);
    positions.push(...a, ...d, ...c, ...a, ...c, ...b);
  }
  return positions;
}

/** A see-through mesh of *positions*, both sides drawn, that writes no depth. */
function bandMesh(name: string, positions: number[], material: THREE.MeshBasicMaterial, opacity: number): THREE.Mesh {
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  const mesh = new THREE.Mesh(geometry, layerMaterial(material, opacity));
  mesh.name = name;
  return mesh;
}

const seeThrough = (parameters: THREE.MeshBasicMaterialParameters) => new THREE.MeshBasicMaterial({ ...parameters, side: THREE.DoubleSide, transparent: true, depthWrite: false });

function bandMutedColour(theme: ViewportTheme): string {
  return colourToken(theme === "dark" ? "muted-on-dark" : "muted");
}

/**
 * The squares of *features* where their sight lines meet the wall of *band*, each feature one mesh, see-through and seen from both
 * sides, the whole cylinder round, the lowest rows below the ground level. With shades, the squares no test point sees on an empty site (a null
 * shade) leave their feature's mesh for one faint mesh of their own, "view_unseen_squares". Nothing else of the cylinder is drawn always.
 * With spotlight (the painting of the features) the grid, the horizon line and the grey picture are there too, hidden until setPointer
 * gives a direction and then drawn only near it (spotlightOf).
 */
export function viewBandLayer(features: readonly BandFeature[], band: ViewBand, northDeg: number, options: ViewBandOptions): THREE.Object3D {
  const layer = new THREE.Group();
  const shadeOf = ([column, row]: Square) => options.shades?.get(`${column},${row}`);
  const unseen = features.flatMap(({ squares }) => squares.filter((square) => shadeOf(square) === null));
  for (const feature of features) {
    const squares = feature.squares.filter((square) => shadeOf(square) !== null);
    if (squares.length === 0) continue;
    const positions = squareQuads(band, northDeg, squares);
    // A fainter feature is never drawn above one kept in view: active, it takes the ordinary strength
    const fainter = options.fainterIds?.includes(feature.id) ?? false;
    const opacity = feature.id === options.activeId ? (fainter ? BAND_OPACITY : BAND_ACTIVE_OPACITY) : options.shades ? BAND_SHADED_OPACITY
      : fainter ? BAND_FAINTER_OPACITY : BAND_OPACITY;
    const mesh = bandMesh(`view_feature_${feature.id}`, positions, seeThrough({ vertexColors: true }), opacity);
    const colours = new THREE.Float32BufferAttribute(new Float32Array(positions.length), 3);
    mesh.geometry.setAttribute("color", colours);
    layer.add(mesh);
    const colour = new THREE.Color(feature.colour), shown = new THREE.Color();
    squares.forEach((square, index) => {
      const share = shadeOf(square);
      if (share === undefined || share === null) shown.copy(colour);
      else shown.set(cividis(share));
      for (let vertex = index * 6; vertex < index * 6 + 6; vertex++) colours.setXYZ(vertex, shown.r, shown.g, shown.b);
    });
  }
  const themed: ((theme: ViewportTheme) => void)[] = [];
  if (unseen.length > 0) {
    const mesh = bandMesh("view_unseen_squares", squareQuads(band, northDeg, unseen), seeThrough({ color: bandMutedColour("light") }), BAND_UNSEEN_OPACITY);
    layer.add(mesh);
    themed.push((theme) => (mesh.material as THREE.MeshBasicMaterial).color.set(bandMutedColour(theme)));
  }
  if (options.spotlight) {
    const spotlight = spotlightOf(band, northDeg, options.skyline ?? null);
    layer.add(...spotlight.objects);
    themed.push(spotlight.applyTheme);
    layerHooks(layer).setPointer = spotlight.setPointer;
    layerHooks(layer).setSkyline = spotlight.setSkyline;
    layerHooks(layer).setSquarePixels = spotlight.setSquarePixels;
  }
  layerHooks(layer).applyTheme = (theme: ViewportTheme) => themed.forEach((apply) => apply(theme));
  return layer;
}

/** A target before a run: the mesh of its surface set, the set's shown name, and the colour of the criterion looking at it ("#RRGGBB"). */
export interface ViewTargetPart {
  name: string;
  /** The stored file name of the set, which tells which part has patches among the shades. */
  file: string;
  colour: string;
  geometry: THREE.BufferGeometry;
}

/**
 * A target after a run: its patches, each a square of four corners in the frame the layer is built in, and for each the share (0 to 1)
 * of what an empty site leaves that is still seen; null: no test point sees the patch on an empty site.
 */
export interface ViewTargetShade {
  name: string;
  /** The stored file name of the set the patches belong to; null when the service names none (the run's record has no view targets). */
  file: string | null;
  quads: number[][][];
  shares: (number | null)[];
}

export interface ViewTargetsOptions {
  /** The patches of the run; absent: no results, and the targets are drawn as outlines. */
  shades?: readonly ViewTargetShade[];
}

// The hatch of a view target: diagonal lines on the screen, so they keep their spacing at any distance (user, 2026-12-12: outlines alone
// were too weak)
export const HATCH_PERIOD_PIXELS = 7;        // from one line to the next, measured along the screen's x
export const HATCH_LINE_PIXELS = 2;          // the width of a line, the same way

/**
 * A see-through hatch in *colour*: the surface is drawn only on diagonal lines across the screen and left out between them. It is pulled
 * forward in depth as the test surfaces are, to draw over the facade the target lies on.
 */
function hatchMaterial(colour: string): THREE.MeshBasicMaterial {
  const material = layerMaterial(new THREE.MeshBasicMaterial({ color: colour, side: THREE.DoubleSide, polygonOffset: true,
                                                               polygonOffsetFactor: -2, polygonOffsetUnits: -8 }));
  material.depthWrite = false;
  material.userData.hatch = true;
  const pixelRatio = typeof window === "undefined" ? 1 : window.devicePixelRatio;
  const dimming = material.onBeforeCompile;
  material.onBeforeCompile = (shader, renderer) => {
    dimming.call(material, shader, renderer);
    shader.fragmentShader = shader.fragmentShader.replace("void main() {",
      `void main() {\n  if (mod(gl_FragCoord.x + gl_FragCoord.y, ${(HATCH_PERIOD_PIXELS * pixelRatio).toFixed(1)}) >= ${(HATCH_LINE_PIXELS * pixelRatio).toFixed(1)}) discard;`);
  };
  material.customProgramCacheKey = () => `view_target_hatch_${pixelRatio}`;
  return material;
}

/** The positions of *quads* (four corners each) as two triangles a quad: the triangle i / 2 of a hit is the quad i. */
function targetQuadPositions(quads: readonly number[][][]): number[] {
  return quads.flatMap(([a, b, c, d]) => [...a, ...b, ...c, ...a, ...c, ...d]);
}

/**
 * The targets of the shown Views criterion. Without results (and for a target whose file has none among the results) each target is an outline, the edges of its faces, in the criterion's
 * colour and drawn over the surface it lies on, and its faces hatched in that colour, so a target and a filled test surface look different. With results (*shades*)
 * each target is its patches in see-through squares coloured by the share still seen, on the ramp of the band's squares; a patch no test
 * point sees on an empty site is left out of its target's mesh for one faint mesh of its own, "view_unseen_patches". The hook
 * hoverLabelAt names what a ray meets first: "View target: <name>" for an outline's surface, the share for a patch.
 */
export function viewTargetsLayer(parts: readonly ViewTargetPart[], options: ViewTargetsOptions): THREE.Object3D {
  const layer = new THREE.Group();
  const pickable: { mesh: THREE.Mesh; labelOfQuad: (quad: number) => string }[] = [];
  const themed: ((theme: ViewportTheme) => void)[] = [];
  const shadedFiles = new Set(options.shades?.map(({ file }) => file));
  const unnamedShades = shadedFiles.has(null);
  // Without results every target is an outline; with them, a target none of the patches belong to keeps its outline, unless a patch
  // names no file (it cannot be told which target it belongs to, so no outline is drawn)
  for (const { name, file, colour, geometry } of parts) {
    if (options.shades !== undefined && (unnamedShades || shadedFiles.has(file))) continue;
    const material = layerMaterial(new THREE.LineBasicMaterial({ color: colour, transparent: true, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -8 }));
    layer.add(new THREE.LineSegments(new THREE.EdgesGeometry(geometry, FEATURE_EDGE_DEGREES), material));
    // The surface is hatched, so it reads as a target and not as a test surface, which is filled; it also answers the pointer
    const surface = new THREE.Mesh(geometry, hatchMaterial(colour));
    surface.name = `view_target_hatch_${name}`;
    surface.userData.castsNoShadow = true;      // the shadow pass would draw it whole, without the gaps
    layer.add(surface);
    pickable.push({ mesh: surface, labelOfQuad: () => messages.viewTargetLabel(name) });
  }
  if (options.shades !== undefined) {
    const unseen: number[][][] = [];
    for (const { name, quads, shares } of options.shades) {
      unseen.push(...quads.filter((_, index) => shares[index] === null));
      const seenQuads = quads.filter((_, index) => shares[index] !== null);
      if (seenQuads.length === 0) continue;
      const positions = targetQuadPositions(seenQuads);
      const mesh = bandMesh(`view_target_${name}`, positions, seeThrough({ vertexColors: true }), BAND_SHADED_OPACITY);
      const colours = new THREE.Float32BufferAttribute(new Float32Array(positions.length), 3);
      mesh.geometry.setAttribute("color", colours);
      const shown = new THREE.Color();
      const labels: string[] = [];
      shares.forEach((share) => {
        if (share === null) return;
        shown.set(cividis(share));
        const quad = labels.length;
        for (let vertex = quad * 6; vertex < quad * 6 + 6; vertex++) colours.setXYZ(vertex, shown.r, shown.g, shown.b);
        labels.push(messages.viewTargetStillSeenLabel(share * 100));
      });
      layer.add(mesh);
      pickable.push({ mesh, labelOfQuad: (quad) => labels[quad] });
    }
    if (unseen.length > 0) {
      const mesh = bandMesh("view_unseen_patches", targetQuadPositions(unseen), seeThrough({ color: bandMutedColour("light") }), BAND_UNSEEN_OPACITY);
      layer.add(mesh);
      pickable.push({ mesh, labelOfQuad: () => messages.viewTargetNotSeen });
      themed.push((theme) => (mesh.material as THREE.MeshBasicMaterial).color.set(bandMutedColour(theme)));
    }
  }
  layerHooks(layer).applyTheme = (theme: ViewportTheme) => themed.forEach((apply) => apply(theme));
  layerHooks(layer).hoverLabelAt = ({ origin, direction }) => {
    const raycaster = new THREE.Raycaster(new THREE.Vector3(...origin), new THREE.Vector3(...direction).normalize());
    const hit = raycaster.intersectObjects(pickable.map(({ mesh }) => mesh), false)[0];
    if (hit === undefined) return null;
    return pickable.find(({ mesh }) => mesh === hit.object)!.labelOfQuad(Math.floor((hit.faceIndex ?? 0) / 2));
  };
  return layer;
}

/**
 * In the window of the features, what the pointer points at: the outline of *square* on the wall of *band*, drawn over everything, and a
 * dashed sight line from the band's eye to the wall point of the square's middle direction, ending on it.
 */
export function viewPointerLayer(band: ViewBand, northDeg: number, square: Square): THREE.Object3D {
  const layer = new THREE.Group();
  const outlineMaterial = layerMaterial(new THREE.LineBasicMaterial({ color: inkColour("light"), depthTest: false, depthWrite: false, transparent: true }));
  const corners = squareQuad(band, square, northDeg).map((corner) => new THREE.Vector3(...corner));
  const outline = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(corners), outlineMaterial);
  outline.name = "pointer_square";
  outline.renderOrder = 10;                 // over the band and the faint surroundings
  const { bearing, altitude } = squareRanges(square);
  const end = landingOf(band, (bearing[0] + bearing[1]) / 2, (altitude[0] + altitude[1]) / 2, northDeg);
  const sightMaterial = layerMaterial(new THREE.LineDashedMaterial({ color: inkColour("light"), depthWrite: false, transparent: true,
                                                                    dashSize: band.radius * BAND_DASH_SHARE, gapSize: band.radius * BAND_DASH_SHARE }));
  const sight = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(...band.eye), new THREE.Vector3(...end)]), sightMaterial);
  sight.computeLineDistances();
  sight.name = "pointer_sight_line";
  layer.add(outline, sight);
  layerHooks(layer).applyTheme = (theme: ViewportTheme) => {
    outlineMaterial.color.set(inkColour(theme));
    sightMaterial.color.set(inkColour(theme));
  };
  return layer;
}

/**
 * In the window of the features, the stroke being drawn, over the band that shows the saved squares: the free squares it gives the active
 * feature in that feature's *colour*, drawn as the active feature's are, and the active feature's squares it takes away crossed out in ink.
 */
export function viewStrokeLayer(band: ViewBand, northDeg: number, stroke: { added: readonly Square[]; colour: string; taken: readonly Square[] }): THREE.Object3D {
  const layer = new THREE.Group();
  const addedMesh = bandMesh("stroke_added", squareQuads(band, northDeg, stroke.added), seeThrough({ color: stroke.colour }), BAND_ACTIVE_OPACITY);
  const crosses: number[] = [];
  for (const square of stroke.taken) {
    const [a, b, c, d] = squareQuad(band, square, northDeg);
    crosses.push(...a, ...c, ...b, ...d);
  }
  const taken = new THREE.BufferGeometry();
  taken.setAttribute("position", new THREE.Float32BufferAttribute(crosses, 3));
  const takenMaterial = layerMaterial(new THREE.LineBasicMaterial({ color: inkColour("light"), transparent: true, depthWrite: false }));
  const takenLines = new THREE.LineSegments(taken, takenMaterial);
  takenLines.name = "stroke_taken";
  layer.add(addedMesh, takenLines);
  layerHooks(layer).applyTheme = (theme: ViewportTheme) => takenMaterial.color.set(inkColour(theme));
  return layer;
}

// Each vertex of the spotlit objects carries the direction from the eye it stands for (skyDirection, unit length): the fade is measured
// between it and the pointed direction, and the grey picture reads the cube map by it.
const SPOTLIGHT_VERTEX_SHADER = `
attribute vec3 skyDirection;
varying vec3 vSkyDirection;
void main() {
  vSkyDirection = skyDirection;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}`;

// 1 within the full angle of the pointed direction, 0 beyond the angle where it is gone, smooth between
const SPOTLIGHT_FADE = `
uniform vec3 pointer;
uniform float fullCos;
uniform float goneCos;
varying vec3 vSkyDirection;
float spotlight() {
  return smoothstep(goneCos, fullCos, dot(normalize(vSkyDirection), pointer));
}`;

// lineStrength: 1 for the major lines and the horizon; for the fine lines it falls as the squares get small on screen
const SPOTLIGHT_LINE_FRAGMENT_SHADER = `${SPOTLIGHT_FADE}
uniform vec3 lineColour;
uniform float lineOpacity;
uniform float lineStrength;
void main() {
  gl_FragColor = vec4(lineColour, lineOpacity * lineStrength * spotlight());
  #include <colorspace_fragment>
}`;

/** How strong the fine lines are for squares *pixels* across on screen: 0 at FINE_GONE_PIXELS or less, 1 at FINE_FULL_PIXELS or more, smooth between. */
function fineLineStrength(pixels: number): number {
  const share = Math.min(1, Math.max(0, (pixels - FINE_GONE_PIXELS) / (FINE_FULL_PIXELS - FINE_GONE_PIXELS)));
  return share * share * (3 - 2 * share);
}

// The cube map's red channel is the context or the terrain, its green the edges of the maximum volume (skyline.ts)
const SKYLINE_FRAGMENT_SHADER = `${SPOTLIGHT_FADE}
uniform samplerCube skyline;
uniform vec3 contextColour;
uniform vec3 outlineColour;
uniform float contextOpacity;
uniform float outlineOpacity;
void main() {
  vec4 seen = textureCube(skyline, normalize(vSkyDirection));
  gl_FragColor = vec4(mix(contextColour, outlineColour, seen.g), max(seen.r * contextOpacity, seen.g * outlineOpacity) * spotlight());
  #include <colorspace_fragment>
}`;

/**
 * The aids of the window that follow the pointer, over the whole wall of *band* (from its bottom up): the grid lines between the squares, the horizon line,
 * and the grey picture of *skyline*, all see-through and writing no depth, drawn before the squares; nowhere else is anything filled in.
 * Hidden at first; *setPointer* shows them near a direction (a unit vector from the eye), at full strength within SPOTLIGHT_FULL_DEG of it
 * and gone at SPOTLIGHT_GONE_DEG, by changing one shared uniform, or hides them (null). *setSkyline* reads another cube map, or none
 * (null): the grey picture then stays hidden while the grid still follows the pointer. *setSquarePixels* tells how wide a square is on
 * screen at the pointer: the fine lines (all but every fifth) fade out as that gets small, the major lines and the horizon stay.
 */
function spotlightOf(band: ViewBand, northDeg: number, skyline: THREE.CubeTexture | null) {
  const shared = { pointer: { value: new THREE.Vector3(0, 1, 0) }, fullCos: { value: Math.cos(SPOTLIGHT_FULL_DEG * RADIANS) },
                   goneCos: { value: Math.cos(SPOTLIGHT_GONE_DEG * RADIANS) } };
  // The altitudes of the grid lines from the wall's bottom (the grid's, or the horizon) up to its top
  const firstRow = Math.round((band.bottomDeg - GRID.bottomDeg) / GRID.squareDeg);
  const altitudes = Array.from({ length: GRID.rows - firstRow + 1 }, (_, index) => GRID.bottomDeg + (firstRow + index) * GRID.squareDeg);
  const placeOf = (bearing: number, altitude: number) => landingOf(band, bearing, altitude, northDeg);
  const directionOf = (bearing: number, altitude: number) => lookupDirection(bearing, altitude, northDeg);
  const objects: THREE.Object3D[] = [];
  const lineColours: THREE.Color[] = [];

  const lines = (name: string, ends: [number, number][], opacity: number, strength = { value: 1 }) => {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.Float32BufferAttribute(ends.flatMap(([bearing, altitude]) => placeOf(bearing, altitude)), 3));
    geometry.setAttribute("skyDirection", new THREE.Float32BufferAttribute(ends.flatMap(([bearing, altitude]) => directionOf(bearing, altitude)), 3));
    const colour = new THREE.Color(bandMutedColour("light"));
    lineColours.push(colour);
    const material = new THREE.ShaderMaterial({ uniforms: { ...shared, lineColour: { value: colour }, lineOpacity: { value: opacity }, lineStrength: strength },
                                                vertexShader: SPOTLIGHT_VERTEX_SHADER, fragmentShader: SPOTLIGHT_LINE_FRAGMENT_SHADER, transparent: true, depthWrite: false });
    const segments = new THREE.LineSegments(geometry, material);
    segments.name = name;
    segments.renderOrder = -1;
    objects.push(segments);
  };
  // Every fifth line (bearings and altitudes that are multiples of MAJOR_LINE_DEG) is a major line, which stays at any zoom; the fine
  // lines between fade out as the squares get small on screen, so a far view shows a grid, not a grey hatch
  const fine: [number, number][] = [], major: [number, number][] = [], horizon: [number, number][] = [];
  const isMajor = (degrees: number) => degrees % MAJOR_LINE_DEG === 0;
  for (let column = 0; column < GRID.columns; column++) {
    const bearing = column * GRID.squareDeg;
    for (let index = 0; index + 1 < altitudes.length; index++) (isMajor(bearing) ? major : fine).push([bearing, altitudes[index]], [bearing, altitudes[index + 1]]);
    for (const altitude of altitudes) (altitude === 0 ? horizon : isMajor(altitude) ? major : fine).push([bearing, altitude], [bearing + GRID.squareDeg, altitude]);
  }
  const fineStrength = { value: 1 };
  lines("band_grid", fine, BAND_GRID_OPACITY, fineStrength);
  lines("band_grid_major", major, BAND_GRID_OPACITY);
  lines("band_horizon", horizon, BAND_HORIZON_OPACITY);

  // The grey picture: the wall in quads of the grid, each corner carrying its direction; drawn only while it has a cube map to read
  const positions: number[] = [], directions: number[] = [], indices: number[] = [];
  for (let column = 0; column <= GRID.columns; column++) {
    for (const altitude of altitudes) {
      positions.push(...placeOf(column * GRID.squareDeg, altitude));
      directions.push(...directionOf(column * GRID.squareDeg, altitude));
    }
  }
  const perColumn = altitudes.length;
  for (let column = 0; column < GRID.columns; column++) {
    for (let index = 0; index + 1 < perColumn; index++) {
      const a = column * perColumn + index, b = a + perColumn, c = b + 1, d = a + 1;
      indices.push(a, d, c, a, c, b);
    }
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  geometry.setAttribute("skyDirection", new THREE.Float32BufferAttribute(directions, 3));
  geometry.setIndex(indices);
  const skylineUniforms = { skyline: { value: skyline }, contextColour: { value: new THREE.Color() }, outlineColour: { value: new THREE.Color() } };
  const material = new THREE.ShaderMaterial({
    uniforms: { ...shared, ...skylineUniforms, contextOpacity: { value: SKYLINE_CONTEXT_OPACITY }, outlineOpacity: { value: SKYLINE_OUTLINE_OPACITY } },
    vertexShader: SPOTLIGHT_VERTEX_SHADER, fragmentShader: SKYLINE_FRAGMENT_SHADER, side: THREE.DoubleSide, transparent: true, depthWrite: false,
  });
  const screen = new THREE.Mesh(geometry, material);
  screen.name = "band_skyline";
  screen.renderOrder = -2;
  objects.push(screen);
  for (const object of objects) object.visible = false;
  let pointed = false;
  const showScreen = () => { screen.visible = pointed && skylineUniforms.skyline.value !== null; };
  const applyTheme = (theme: ViewportTheme) => {
    for (const colour of lineColours) colour.set(bandMutedColour(theme));
    skylineUniforms.contextColour.value.set(bandMutedColour(theme));
    skylineUniforms.outlineColour.value.set(inkColour(theme));
  };
  applyTheme("light");
  return {
    objects,
    applyTheme,
    setPointer: (direction: Point3 | null) => {
      if (direction !== null) shared.pointer.value.set(...direction).normalize();
      pointed = direction !== null;
      for (const object of objects) if (object !== screen) object.visible = pointed;
      showScreen();
    },
    setSkyline: (texture: THREE.CubeTexture | null) => {
      skylineUniforms.skyline.value = texture;
      showScreen();
    },
    setSquarePixels: (pixels: number) => { fineStrength.value = fineLineStrength(pixels); },
  };
}
