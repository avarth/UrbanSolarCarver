import * as THREE from "three";
import { act } from "react";
import { afterEach, expect, test } from "vitest";
import type { CriterionEntry, InputFileInfo } from "../api_client/client";
import { renderForTest, type RenderedOverlay } from "../viewer_overlays/render_for_test";
import { useSurfaceSetDrawing } from "./use_surface_set_drawing";

type Drawing = ReturnType<typeof useSurfaceSetDrawing>;

let rendered: RenderedOverlay | null = null;
let latest: Drawing | null = null;

afterEach(() => {
  rendered?.unmount();
  rendered = null;
  latest = null;
});

const meshOf = (triangles: number) => new THREE.BufferGeometry().setAttribute("position", new THREE.BufferAttribute(new Float32Array(9 * triangles), 3));
const BY_FILE = { "a.obj": meshOf(1), "b.obj": meshOf(2) };
const SETS: InputFileInfo[] = [{ name: "a.obj", triangle_count: 1 }, { name: "b.obj", triangle_count: 2 }, { name: "c.obj", triangle_count: 3 }];
const DAYLIGHT: CriterionEntry = { id: "1", name: "Daylight", named_by_user: true, colour: "#4477aa", bypassed: false, energy_weighted: false,
                                   view_look_at: "features", test_surface_files: ["a.obj"], settings: {} };

/** Renders the hook with *sets*, keeping what it returned last in `latest`. */
function Probe({ sets }: { sets: InputFileInfo[] }) {
  latest = useSurfaceSetDrawing(sets, DAYLIGHT, BY_FILE);
  return null;
}

test("the set whose row is pointed at is given with its mesh, ticked or not, until no row is pointed at", () => {
  rendered = renderForTest(<Probe sets={SETS} />);
  expect(latest!.pointedSet).toBeNull();
  act(() => latest!.pointSurfaceSet("b.obj"));
  expect(latest!.pointedSet).toEqual({ file: "b.obj", geometry: BY_FILE["b.obj"] });
  act(() => latest!.setSurfaceSetsShown(["b.obj"], false));
  expect(latest!.pointedSet?.file).toBe("b.obj");
  act(() => latest!.pointSurfaceSet(null));
  expect(latest!.pointedSet).toBeNull();
});

test("a pointed set that was removed, or that has no mesh, gives nothing to draw", () => {
  rendered = renderForTest(<Probe sets={SETS} />);
  act(() => latest!.pointSurfaceSet("c.obj"));
  expect(latest!.pointedSet).toBeNull();
  act(() => latest!.pointSurfaceSet("b.obj"));
  rendered.rerender(<Probe sets={SETS.filter((set) => set.name !== "b.obj")} />);
  expect(latest!.pointedSet).toBeNull();
});

test("pointing at a row leaves the drawing as it was, so the test surfaces layer is not made again", () => {
  rendered = renderForTest(<Probe sets={SETS} />);
  const before = latest!.surfaceSets;
  act(() => latest!.pointSurfaceSet("b.obj"));
  expect(latest!.surfaceSets).toBe(before);
});

test("a pointed set that is removed and comes back is not drawn until its row is pointed at again", () => {
  rendered = renderForTest(<Probe sets={SETS} />);
  act(() => latest!.pointSurfaceSet("b.obj"));
  rendered.rerender(<Probe sets={SETS.filter((set) => set.name !== "b.obj")} />);
  rendered.rerender(<Probe sets={SETS} />);
  expect(latest!.pointedSet).toBeNull();
});
