import * as THREE from "three";
import { expect, test } from "vitest";
import { snapCandidates, snappedPoint, type SnapCandidates } from "./snap_candidates";
import type { PlanPoint } from "./alignment";

test("snapCandidates of a 10 m box give its four plan corners once", () => {
  const box = new THREE.BoxGeometry(10, 10, 10);
  const { corners, edges } = snapCandidates([box], [100, 200, 0], []);
  const sorted = [...corners].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  expect(sorted).toEqual([[95, 195], [95, 205], [105, 195], [105, 205]]);
  expect(edges.length).toBe(4);
});

test("snapCandidates skips null geometries and adds the outlines of sites", () => {
  const outline: [number, number, number][] = [[0, 0, 5], [10, 0, 5], [10, 10, 5]];
  const { corners, edges } = snapCandidates([null], [0, 0, 0], [outline]);
  expect(corners.length).toBe(3);
  expect(edges.length).toBe(3);
});

const candidates: SnapCandidates = { corners: [[10, 10]], edges: [[[0, 0], [100, 0]]] };
const toScreen = (point: PlanPoint): [number, number] => [point[0] * 10, point[1] * 10];

test("snappedPoint prefers a corner within 10 pixels, then an edge, then the ground point", () => {
  // corner at screen (100, 100)
  expect(snappedPoint([10.5, 10.5], [105, 105], candidates, toScreen)).toEqual({ point: [10, 10], snap: "vertex" });
  // 5 px above the edge, far from the corner: the edge point below the pointer
  expect(snappedPoint([30, 0.5], [300, 5], candidates, toScreen)).toEqual({ point: [30, 0], snap: "edge" });
  // 50 px from anything
  expect(snappedPoint([30, 5], [300, 50], candidates, toScreen)).toEqual({ point: [30, 5], snap: null });
});
