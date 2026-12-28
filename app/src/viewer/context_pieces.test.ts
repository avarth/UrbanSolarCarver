// @vitest-environment node
// The flat pieces of the surroundings the picker draws: the clicked triangle and its
// neighbours across shared edges that lie in its plane; and the face nearest a point kept from before. What belongs to a piece is
// tested on the cases the service reads too (shared_flat_piece_cases.test.ts).
import * as THREE from "three";
import { expect, test } from "vitest";
import { faceAt, flatPieceFaces, trianglesOf, type Triangle } from "./context_pieces";

/** A geometry of these triangles, each with its own three vertices (as the loaders give a file: corners repeated where faces meet). */
function soup(triangles: Triangle[]): THREE.BufferGeometry {
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(triangles.flat(2), 3));
  return geometry;
}

const QUAD: Triangle[] = [[[0, 0, 0], [1, 0, 0], [1, 1, 0]], [[0, 0, 0], [1, 1, 0], [0, 1, 0]]];

test("an indexed quad, whose triangles share their vertices, is one piece too", () => {
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute([0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0], 3));
  geometry.setIndex([0, 1, 2, 0, 2, 3]);
  expect(flatPieceFaces(geometry, 0)).toEqual([0, 1]);
  expect(trianglesOf(geometry, [1])).toEqual([[[0, 0, 0], [1, 1, 0], [0, 1, 0]]]);
});

test("faceAt finds the face under a point, or near it within 5 cm; farther, none", () => {
  const geometry = soup([...QUAD, [[5, 0, 0], [6, 0, 0], [6, 1, 0]]]);
  expect(faceAt(geometry, [0.8, 0.2, 0])).toBe(0);
  expect(faceAt(geometry, [0.2, 0.8, 0.03])).toBe(1);
  expect(faceAt(geometry, [5.9, 0.1, -0.04])).toBe(2);
  expect(faceAt(geometry, [3, 0.5, 0])).toBeNull();
  expect(faceAt(geometry, [0.2, 0.8, 0.2])).toBeNull();
  expect(faceAt(geometry, [0.2, 0.8, 0.2], 0.5)).toBe(1);
  // Beside a face, past its edge: the distance is to the edge
  expect(faceAt(geometry, [6.04, 0.5, 0])).toBe(2);
});
