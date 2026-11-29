// The grey skyline of the window of the view features: what the eye in the middle of the site sees in each direction
// (design/preserve-views.md, "The grey skyline"). The surroundings are rendered from the eye into a cube map, in two channels: red where
// the context or the terrain is seen, green on the edges of the maximum volume, nothing (alpha 0) elsewhere. The band reads it by the
// bearing and altitude each place of its wall stands for (lookupDirection), and gives the channels their colours there, so a
// change of theme draws nothing again. No service call. Also the eye: where it stands, its default height, and whether it is in a building.
import * as THREE from "three";
import type { Bounds3, Point3 } from "./local_origin";
import type { Hemisphere } from "./sky_dome";
import { directionVector } from "./view_band";

/** The colour the surroundings are rendered in: the cube map's channel of "context or terrain". */
export const SKYLINE_CONTEXT = new THREE.Color(1, 0, 0);
/** The colour the edges of the maximum volume are rendered in: the cube map's channel of "outline". */
export const SKYLINE_OUTLINE = new THREE.Color(0, 1, 0);
const OUTLINE_LAYER = "max_volume";
const NEAR_METRES = 0.1;
const LOWEST_DEFAULT_EYE_M = 1.5;          // a standing person's eyes
const ENCLOSED_STEP_M = 3;                 // about a storey
// Up first: most places in the open have sky above, so the test usually ends after one ray
const ENCLOSING_RAYS = [[0, 0, 1], [1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0]].map(([x, y, z]) => new THREE.Vector3(x, y, z));

/**
 * The eye: above the centre of the scene *hemisphere* in plan (the middle of the site, of the maximum volume and the test surfaces
 * together, where the compass ring is centred), *eyeHeightM* above the base of the maximum volume, never below the base or above its top.
 */
export function eyeOf(hemisphere: Hemisphere, maxVolumeBounds: Bounds3, eyeHeightM: number): Point3 {
  const [[, , bottom], [, , top]] = maxVolumeBounds;
  return [hemisphere.centre[0], hemisphere.centre[1], bottom + Math.min(top - bottom, Math.max(0, eyeHeightM))];
}

/**
 * The eye's height (m above the base of the maximum volume) while none is stored: the middle height of the test surfaces, not below
 * LOWEST_DEFAULT_EYE_M nor above the maximum volume's top (half its height without test surfaces); then, while *enclosedAt* that height
 * (the middle of the site inside a building), ENCLOSED_STEP_M higher, until it is not or the top is reached.
 */
export function defaultEyeHeightM(maxVolumeBounds: Bounds3, testSurfaceBounds: Bounds3 | null, enclosedAt: (heightM: number) => boolean): number {
  const [bottom, top] = [maxVolumeBounds[0][2], maxVolumeBounds[1][2]];
  const height = top - bottom;
  let eyeHeight = testSurfaceBounds === null ? height / 2
    : Math.min(height, Math.max(LOWEST_DEFAULT_EYE_M, (testSurfaceBounds[0][2] + testSurfaceBounds[1][2]) / 2 - bottom));
  while (eyeHeight < height && enclosedAt(eyeHeight)) eyeHeight = Math.min(height, eyeHeight + ENCLOSED_STEP_M);
  return eyeHeight;
}

/**
 * The direction of the cube map to read for a bearing and an altitude (degrees). A cube map rendered by a CubeCamera is read in the
 * frame it was rendered in, the model's, so this is the model's direction toward that bearing and altitude.
 */
export function lookupDirection(bearingDeg: number, altitudeDeg: number, northDeg: number): Point3 {
  return directionVector(bearingDeg, altitudeDeg, northDeg);
}

/**
 * What the cube map is rendered from: the meshes of each object in the surroundings' channel, and the lines of the maximum volume (the
 * object named "max_volume", as the scene names its layers) in the outline's channel, where each stands. The objects' geometry is drawn as
 * it is; the two materials are new.
 */
export function skylineScene(objects: readonly THREE.Object3D[]): THREE.Scene {
  const scene = new THREE.Scene();
  const surroundings = new THREE.MeshBasicMaterial({ color: SKYLINE_CONTEXT, side: THREE.DoubleSide });
  const outline = new THREE.LineBasicMaterial({ color: SKYLINE_OUTLINE });
  for (const root of objects) {
    root.updateMatrixWorld(true);
    const isOutline = root.name === OUTLINE_LAYER;
    root.traverse((object) => {
      let drawn: THREE.Object3D | null = null;
      if (isOutline && object instanceof THREE.LineSegments) drawn = new THREE.LineSegments(object.geometry, outline);
      else if (!isOutline && object instanceof THREE.Mesh) drawn = new THREE.Mesh(object.geometry, surroundings);
      if (drawn === null) return;
      drawn.matrixAutoUpdate = false;
      drawn.matrix.copy(object.matrixWorld);
      drawn.matrixWorld.copy(object.matrixWorld);
      scene.add(drawn);
    });
  }
  return scene;
}

/**
 * The cube map of what *eye* sees of *objects* (skylineScene), *faceSize* pixels a face, as the render target that holds it (its texture is
 * the cube map). The renderer's clear colour is set back as it was. The caller disposes the target, while the renderer still lives.
 */
export function skylineCubeMap(renderer: THREE.WebGLRenderer, objects: readonly THREE.Object3D[], eye: Point3, faceSize = 512): THREE.WebGLCubeRenderTarget {
  const scene = skylineScene(objects);
  const reach = new THREE.Box3();
  for (const object of objects) reach.expandByObject(object);
  const eyePoint = new THREE.Vector3(...eye);
  // The far plane just beyond the farthest corner of what is drawn
  const farthestCorner = reach.isEmpty() ? new THREE.Vector3() : new THREE.Vector3(
    Math.max(Math.abs(eyePoint.x - reach.min.x), Math.abs(reach.max.x - eyePoint.x)), Math.max(Math.abs(eyePoint.y - reach.min.y), Math.abs(reach.max.y - eyePoint.y)),
    Math.max(Math.abs(eyePoint.z - reach.min.z), Math.abs(reach.max.z - eyePoint.z)));
  const target = new THREE.WebGLCubeRenderTarget(faceSize);
  const camera = new THREE.CubeCamera(NEAR_METRES, farthestCorner.length() + 1, target);
  camera.position.copy(eyePoint);
  const clearColour = renderer.getClearColor(new THREE.Color()), clearAlpha = renderer.getClearAlpha();
  renderer.setClearColor(0x000000, 0);
  camera.update(renderer, scene);
  renderer.setClearColor(clearColour, clearAlpha);
  const materials = new Set<THREE.Material>();
  scene.traverse((object) => { if (object instanceof THREE.Mesh || object instanceof THREE.LineSegments) materials.add(object.material as THREE.Material); });
  for (const material of materials) material.dispose();
  return target;
}

/**
 * Whether *eye* stands inside a building of the context: the ray straight up meets a mesh of *context* (a roof), and so does each ray along
 * plus and minus x and y (walls all round), at any distance. The ray down is not cast: a building mesh may have no floor. A count of
 * crossings along one ray would fail on the open meshes city models have. The rays go up first and the test stops at the first that
 * meets nothing, since each scans every triangle of the context. *context* is a layer's object (its meshes where they stand) or bare
 * geometry; either way both sides of every face count, whatever material the meshes have: from inside a closed building with outward
 * normals every face is seen from the back, which a mesh of the default material would not report. The test's own material is freed.
 */
export function eyeIsEnclosed(context: THREE.Object3D | THREE.BufferGeometry | null, eye: Point3): boolean {
  if (context === null) return false;
  const bothSides = new THREE.MeshBasicMaterial({ side: THREE.DoubleSide });
  const meshes: THREE.Mesh[] = [];
  if (context instanceof THREE.BufferGeometry) meshes.push(new THREE.Mesh(context, bothSides));
  else {
    context.updateMatrixWorld(true);
    context.traverse((object) => {
      if (!(object instanceof THREE.Mesh)) return;
      const tested = new THREE.Mesh(object.geometry, bothSides);
      tested.matrixAutoUpdate = false;
      tested.matrixWorld.copy(object.matrixWorld);
      meshes.push(tested);
    });
  }
  const origin = new THREE.Vector3(...eye);
  const raycaster = new THREE.Raycaster();
  const enclosed = ENCLOSING_RAYS.every((direction) => {
    raycaster.set(origin, direction);
    return raycaster.intersectObjects(meshes, false).length > 0;
  });
  bothSides.dispose();
  return enclosed;
}
