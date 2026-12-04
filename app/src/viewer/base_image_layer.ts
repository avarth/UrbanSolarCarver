// The base image in the 3D view: the user's own map or plan as a textured plane lying flat at the level of the grid, under the model.
// The plane is built once as a 1 x 1 square and sized, turned and placed from the alignment (placeBaseImage), so a change of
// alignment moves the mesh and never rebuilds the texture.
import * as THREE from "three";
import type { Alignment, ImageSize } from "../base_image/alignment";
import type { Point3 } from "./local_origin";

const DEGREES = Math.PI / 180;

/**
 * The base image as a second view draws it (the window of the view features): the decoded bitmap, from which that view makes a plane
 * of its own, and what places and fades the plane as the main view's.
 */
export interface BaseImagePicture {
  bitmap: ImageBitmap;
  size: ImageSize;
  /** The alignment the main view's plane shows: the stored one, or the two-point match's preview. */
  alignment: Alignment;
  opacity: number;
  /** The local origin both views draw around. */
  origin: Point3;
}

/** The size the image is placed by: the decoded bitmap's, which already follows the EXIF orientation. */
export function planeSizeFromBitmap(bitmap: { width: number; height: number }): ImageSize {
  return { width: bitmap.width, height: bitmap.height };
}

/**
 * A 1 x 1 plane showing *bitmap*, transparent so the opacity slider works, drawn first and pushed back in depth so a coplanar face
 * and the grid draw over it. three.js ignores flipY for an ImageBitmap, so the plane's v coordinates are flipped instead; a bitmap
 * larger than the GPU's texture limit is resized by three.js when it uploads it.
 */
export function baseImageLayer(bitmap: ImageBitmap): THREE.Mesh {
  const geometry = new THREE.PlaneGeometry(1, 1);
  const uv = geometry.getAttribute("uv");
  for (let index = 0; index < uv.count; index++) uv.setY(index, 1 - uv.getY(index));
  const texture = new THREE.Texture(bitmap);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.generateMipmaps = true;
  texture.minFilter = THREE.LinearMipmapLinearFilter;
  texture.needsUpdate = true;
  const material = new THREE.MeshBasicMaterial({
    map: texture, transparent: true, opacity: 1, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1,
  });
  const mesh = new THREE.Mesh(geometry, material);
  mesh.renderOrder = -1;
  return mesh;
}

/**
 * Sizes the plane to the image's metres, turns it by the alignment's turn (clockwise from +Y; three.js turns counterclockwise, so
 * the angle is negated) and puts its centre where the alignment says, relative to the local origin, at z = 0 (the grid's level).
 */
export function placeBaseImage(mesh: THREE.Mesh, alignment: Alignment, size: ImageSize, origin: Point3): void {
  mesh.scale.set(size.width * alignment.metres_per_pixel, size.height * alignment.metres_per_pixel, 1);
  mesh.rotation.set(0, 0, -alignment.turn_deg * DEGREES);
  mesh.position.set(alignment.centre_x - origin[0], alignment.centre_y - origin[1], 0);
  mesh.updateMatrix();
}

export function setBaseImageOpacity(mesh: THREE.Mesh, opacity: number): void {
  (mesh.material as THREE.MeshBasicMaterial).opacity = opacity;
}
