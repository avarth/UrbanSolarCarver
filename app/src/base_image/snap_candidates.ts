// The corners and edges of the model that a click of an alignment tool snaps to: the feature edges of the maximum volume and of the
// context, and the outlines of the drawn sites. Points are in the model's own coordinates (the geometry's positions plus the local
// origin) and keep their height, so a roof corner and the footprint corner under it are two candidates: each is measured on the
// screen where it is drawn. The nearest one within SNAP_PIXELS on the screen wins, as in sites/site_drawing.ts, and gives its plan
// point (x, y), where the image lies.
import * as THREE from "three";
import { nearestOnSegment, SNAP_PIXELS, type ScreenPoint } from "../sites/site_drawing";
import type { SitePoint } from "../sites/site_geometry";
import type { Point3 } from "../viewer/local_origin";
import type { PlanPoint } from "./alignment";

export interface SnapCandidates { corners: Point3[]; edges: [Point3, Point3][] }

const FEATURE_EDGE_DEGREES = 30;   // an edge between faces that meet at more than this angle is a corner line of the model
const POINT_STEP = 0.01;           // metres: points that agree to this in x, y and z are one point
const MIN_EDGE_LENGTH = 0.001;     // metres in plan; a vertical edge has no length there and gives only its corner

const rounded = (value: number) => Math.round(value / POINT_STEP);
const cornerKey = (point: Point3) => `${rounded(point[0])},${rounded(point[1])},${rounded(point[2])}`;
const edgeKey = (a: Point3, b: Point3) => [cornerKey(a), cornerKey(b)].sort().join("|");

export function snapCandidates(geometries: readonly (THREE.BufferGeometry | null)[], origin: Point3, outlines: readonly SitePoint[][]): SnapCandidates {
  const corners = new Map<string, Point3>();
  const edges = new Map<string, [Point3, Point3]>();

  const addCorner = (point: Point3) => {
    if (!corners.has(cornerKey(point))) corners.set(cornerKey(point), point);
  };
  const addEdge = (a: Point3, b: Point3) => {
    addCorner(a);
    addCorner(b);
    if (Math.hypot(b[0] - a[0], b[1] - a[1]) < MIN_EDGE_LENGTH) return;
    const key = edgeKey(a, b);
    if (!edges.has(key)) edges.set(key, [a, b]);
  };

  for (const geometry of geometries) {
    if (!geometry) continue;
    const positions = new THREE.EdgesGeometry(geometry, FEATURE_EDGE_DEGREES).getAttribute("position");
    // The edges geometry is a list of segments: every two positions are the ends of one edge.
    for (let i = 0; i + 1 < positions.count; i += 2) {
      addEdge(
        [positions.getX(i) + origin[0], positions.getY(i) + origin[1], positions.getZ(i) + origin[2]],
        [positions.getX(i + 1) + origin[0], positions.getY(i + 1) + origin[1], positions.getZ(i + 1) + origin[2]],
      );
    }
  }
  for (const outline of outlines) {
    for (let i = 0; i < outline.length; i++) {
      const a = outline[i], b = outline[(i + 1) % outline.length];
      addEdge([a[0], a[1], a[2]], [b[0], b[1], b[2]]);
    }
  }
  return { corners: [...corners.values()], edges: [...edges.values()] };
}

const screenDistance = (a: ScreenPoint, b: ScreenPoint) => Math.hypot(a[0] - b[0], a[1] - b[1]);

/**
 * Where a click at *pointer* puts a model point, *ground* being the pointer on the ground plane: the plan point of the nearest corner
 * within SNAP_PIXELS, else of the nearest point of an edge within it, else the ground point. *toScreen* gives a model point's place on
 * the screen in pixels, at its own height.
 */
export function snappedPoint(ground: PlanPoint, pointer: ScreenPoint, candidates: SnapCandidates,
                             toScreen: (point: Point3) => ScreenPoint | null): { point: PlanPoint; snap: "vertex" | "edge" | null } {
  let nearestCorner: { point: Point3; distance: number } | null = null;
  for (const corner of candidates.corners) {
    const onScreen = toScreen(corner);
    if (!onScreen) continue;
    const distance = screenDistance(onScreen, pointer);
    if (distance <= SNAP_PIXELS && (!nearestCorner || distance < nearestCorner.distance)) nearestCorner = { point: corner, distance };
  }
  if (nearestCorner) return { point: [nearestCorner.point[0], nearestCorner.point[1]], snap: "vertex" };

  let nearestEdge: { point: PlanPoint; distance: number } | null = null;
  for (const [a, b] of candidates.edges) {
    const aScreen = toScreen(a), bScreen = toScreen(b);
    if (!aScreen || !bScreen) continue;
    const { t, point } = nearestOnSegment(aScreen, bScreen, pointer);
    const distance = screenDistance(point, pointer);
    if (distance <= SNAP_PIXELS && (!nearestEdge || distance < nearestEdge.distance)) {
      nearestEdge = { point: [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t], distance };
    }
  }
  if (nearestEdge) return { point: nearestEdge.point, snap: "edge" };
  return { point: ground, snap: null };
}
