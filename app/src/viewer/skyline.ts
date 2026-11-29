// The grey skyline of the window of the view features: what the eye in the middle of the site sees in each direction
// (design/preserve-views.md, "The grey skyline"). The surroundings are rendered from the eye into a cube map, in two channels: red where
// the context or the terrain is seen, green on the edges of the maximum volume, nothing (alpha 0) elsewhere. The band reads it by the
// bearing and altitude each place of its wall stands for (lookupDirection), and gives the channels their colours there, so a change of
// theme draws nothing again. No service call.
import * as THREE from "three";
import type { Bounds3, Point3 } from "./local_origin";
import { directionVector } from "./view_band";

/** The colour the surroundings are rendered in: the cube map's channel of "context or terrain". */
export const SKYLINE_CONTEXT = new THREE.Color(1, 0, 0);
/** The colour the edges of the maximum volume are rendered in: the cube map's channel of "outline". */
export const SKYLINE_OUTLINE = new THREE.Color(0, 1, 0);
const OUTLINE_LAYER = "max_volume";
const NEAR_METRES = 0.1;

/** The eye: the middle of the maximum volume in plan, *eyeHeightM* above its base (half its height when null), never above its top. */
export function eyeOf(maxVolumeBounds: Bounds3, eyeHeightM: number | null): Point3 {
  const [[x0, y0, bottom], [x1, y1, top]] = maxVolumeBounds;
  const height = top - bottom;
  const above = eyeHeightM === null ? height / 2 : Math.min(height, Math.max(0, eyeHeightM));
  return [(x0 + x1) / 2, (y0 + y1) / 2, bottom + above];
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
 * The cube map of what *eye* sees of *objects* (skylineScene), *faceSize* pixels a face. Disposing the texture frees its render target too.
 * The renderer's clear colour is set back as it was.
 */
export function skylineCubeMap(renderer: THREE.WebGLRenderer, objects: readonly THREE.Object3D[], eye: Point3, faceSize = 512): THREE.CubeTexture {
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
  target.texture.addEventListener("dispose", () => target.dispose());
  return target.texture;
}
