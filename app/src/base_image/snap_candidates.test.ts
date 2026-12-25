// @vitest-environment node
import * as THREE from "three";
import { expect, test } from "vitest";
import type { Point3 } from "../viewer/local_origin";
import { snapCandidates, snappedPoint, type SnapCandidates } from "./snap_candidates";

test("snapCandidates of a 10 m box give its 8 corners once: 4 plan positions at two heights, and its 8 level edges", () => {
  const box = new THREE.BoxGeometry(10, 10, 10);
  const { corners, edges } = snapCandidates([box], [100, 200, 3], []);
  const sorted = [...corners].sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2]);
  expect(sorted).toEqual([
    [95, 195, -2], [95, 195, 8], [95, 205, -2], [95, 205, 8], [105, 195, -2], [105, 195, 8], [105, 205, -2], [105, 205, 8],
  ]);
  expect(edges.length).toBe(8);               // the 4 vertical edges have no length in plan and give only their corners
});

test("snapCandidates skips null geometries and adds the outlines of sites at their heights", () => {
  const outline: Point3[] = [[0, 0, 5], [10, 0, 5], [10, 10, 6]];
  const { corners, edges } = snapCandidates([null], [0, 0, 0], [outline]);
  expect(corners).toEqual(outline);
  expect(edges.length).toBe(3);
});

const candidates: SnapCandidates = { corners: [[10, 10, 0]], edges: [[[0, 0, 0], [100, 0, 0]]] };
const toScreen = (point: Point3): [number, number] => [point[0] * 10, point[1] * 10];

test("snappedPoint prefers a corner within 10 pixels, then an edge, then the ground point", () => {
  // corner at screen (100, 100)
  expect(snappedPoint([10.5, 10.5], [105, 105], candidates, toScreen)).toEqual({ point: [10, 10], snap: "vertex" });
  // 5 px above the edge, far from the corner: the edge point below the pointer
  expect(snappedPoint([30, 0.5], [300, 5], candidates, toScreen)).toEqual({ point: [30, 0], snap: "edge" });
  // 50 px from anything
  expect(snappedPoint([30, 5], [300, 50], candidates, toScreen)).toEqual({ point: [30, 5], snap: null });
});

test("a corner is snapped to where it is drawn: a roof corner drawn 30 px from its ground point", () => {
  // A near-top perspective view: a point is drawn 1 px further right for each metre of height
  const tilted = (point: Point3): [number, number] => [point[0] * 10 + point[2], point[1] * 10];
  const roof: SnapCandidates = { corners: [[10, 10, 30]], edges: [] };
  // The pointer 5 px from the drawn roof corner (130, 100), 35 px from its ground projection (100, 100)
  expect(snappedPoint([13.5, 10], [135, 100], roof, tilted)).toEqual({ point: [10, 10], snap: "vertex" });
  // At the ground projection, 30 px from the drawn corner: no snap
  expect(snappedPoint([10, 10], [100, 100], roof, tilted)).toEqual({ point: [10, 10], snap: null });
});

test("an edge is snapped to where it is drawn, and gives the plan point under the pointer", () => {
  const tilted = (point: Point3): [number, number] => [point[0] * 10 + point[2], point[1] * 10];
  const eave: SnapCandidates = { corners: [], edges: [[[0, 0, 20], [0, 100, 20]]] };   // drawn along x = 20 px
  expect(snappedPoint([2.4, 50], [24, 500], eave, tilted)).toEqual({ point: [0, 50], snap: "edge" });
});
