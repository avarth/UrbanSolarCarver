// @vitest-environment node
import * as THREE from "three";
import { expect, test } from "vitest";
import type { SitePoint } from "./site_geometry";
import { siteVolumeGeometry } from "./site_volume";

const SQUARE: SitePoint[] = [[0, 0, 0], [10, 0, 0], [10, 10, 2], [0, 10, 0]];

function boundsOf(geometry: THREE.BufferGeometry) {
  geometry.computeBoundingBox();
  return geometry.boundingBox!;
}

/** The centres of the triangles whose three corners are at height *z*. */
function triangleCentresAt(geometry: THREE.BufferGeometry, z: number): [number, number][] {
  const position = geometry.getAttribute("position");
  const index = geometry.getIndex();
  const corner = (i: number) => (index === null ? i : index.getX(i));
  const count = index === null ? position.count : index.count;
  const centres: [number, number][] = [];
  for (let i = 0; i < count; i += 3) {
    const corners = [corner(i), corner(i + 1), corner(i + 2)];
    if (corners.every((c) => Math.abs(position.getZ(c) - z) < 1e-6)) {
      centres.push([corners.reduce((sum, c) => sum + position.getX(c), 0) / 3, corners.reduce((sum, c) => sum + position.getY(c), 0) / 3]);
    }
  }
  return centres;
}

test("a site's volume stands on its vertices and has a flat top at the lowest vertex plus its height", () => {
  const box = boundsOf(siteVolumeGeometry({ points: SQUARE }, 30, [0, 0, 0]));
  expect(box.min.toArray()).toEqual([0, 0, 0]);
  expect(box.max.toArray()).toEqual([10, 10, 30]);
});

test("the volume is in local coordinates, less the origin", () => {
  const box = boundsOf(siteVolumeGeometry({ points: SQUARE }, 30, [100, 200, -5]));
  expect(box.min.toArray()).toEqual([-100, -200, 5]);
  expect(box.max.toArray()).toEqual([-90, -190, 35]);
});

test("the top leaves a hole out, and the hole's walls go up to it", () => {
  const hole: SitePoint[] = [[4, 4, 0], [6, 4, 0], [6, 6, 0], [4, 6, 0]];
  const geometry = siteVolumeGeometry({ points: SQUARE, holes: [hole] }, 30, [0, 0, 0]);
  const top = triangleCentresAt(geometry, 30);
  expect(top.length).toBeGreaterThan(0);
  expect(top.some(([x, y]) => x > 4 && x < 6 && y > 4 && y < 6)).toBe(false);
  const position = geometry.getAttribute("position");
  const holeCornerAtTop = Array.from({ length: position.count }, (_, i) => [position.getX(i), position.getY(i), position.getZ(i)])
    .some(([x, y, z]) => x === 4 && y === 4 && z === 30);
  expect(holeCornerAtTop).toBe(true);
});
