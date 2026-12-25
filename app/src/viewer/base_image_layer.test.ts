// @vitest-environment node
import { expect, test } from "vitest";
import * as THREE from "three";
import { placeBaseImage, planeSizeFromBitmap } from "./base_image_layer";

test("planeSizeFromBitmap takes the decoded size, which follows the EXIF orientation", () => {
  expect(planeSizeFromBitmap({ width: 300, height: 400 })).toEqual({ width: 300, height: 400 });
});

test("placeBaseImage sizes, turns and places the plane relative to the local origin", () => {
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(1, 1));
  placeBaseImage(mesh, { centre_x: 110, centre_y: 220, metres_per_pixel: 0.5, turn_deg: 90 }, { width: 200, height: 100 }, [100, 200, 5]);
  expect([mesh.scale.x, mesh.scale.y]).toEqual([100, 50]);
  expect([mesh.position.x, mesh.position.y, mesh.position.z]).toEqual([10, 20, 0]);
  expect(mesh.rotation.z).toBeCloseTo(-Math.PI / 2, 9);
});

test("placeBaseImage follows the local origin", () => {
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(1, 1));
  const alignment = { centre_x: 110, centre_y: 220, metres_per_pixel: 1, turn_deg: 0 };
  placeBaseImage(mesh, alignment, { width: 10, height: 10 }, [100, 200, 0]);
  placeBaseImage(mesh, alignment, { width: 10, height: 10 }, [90, 150, -3]);
  expect([mesh.position.x, mesh.position.y]).toEqual([20, 70]);
});
