// @vitest-environment node
// The flat piece of a clicked surface on the same cases as the service (tests/test_shared_cases.py): the file gives, for each triangle
// clicked, the triangles of its piece.
import { readFileSync } from "node:fs";
import * as THREE from "three";
import { expect, test } from "vitest";
import { flatPieceFaces, type Triangle } from "./context_pieces";

const { cases } = JSON.parse(readFileSync("../tests/data/flat_piece_cases.json", "utf8")) as
  { cases: { name: string; triangles: Triangle[]; pieces: number[][] }[] };

test.each(cases.map((each) => [each.name, each] as const))("%s, as in the service", (_name, { triangles, pieces }) => {
  const geometry = new THREE.BufferGeometry();        // each triangle with corners of its own, as the loaders give a file
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(triangles.flat(2), 3));
  expect(triangles.map((_triangle, face) => flatPieceFaces(geometry, face))).toEqual(pieces);
});
