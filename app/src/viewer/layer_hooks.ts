// What a layer's three.js object offers the scene and the view beside its meshes, kept in its userData. The builders (layers.ts,
// ground_grid.ts, compass_ring.ts) set these and the scene and the hooks of the 3D pane call them, both through layerHooks, so each is typed
// where it is written and where it is read.
import type * as THREE from "three";
import type { ViewportTheme } from "./colour_scales";
import type { Point3 } from "./local_origin";
import type { StudyView } from "./study_values";

/** Where the test surfaces of one part are cut: in its colour at and above *z* (local coordinates, m), grey below it. */
export interface TestSurfacesCut {
  part: string;
  z: number;
}

export interface LayerHooks {
  /** Colours that follow the viewport theme (edges, labels, the accent colour). */
  applyTheme?: (theme: ViewportTheme) => void;
  /** Called after every camera move, for edges that depend on where the camera is (the carved voxels' outline). */
  followCamera?: (cameraPosition: THREE.Vector3) => void;
  /** What the view's accessible name says of the layer: a count of its voxels, storeys, patches or points. */
  summary?: string;
  /** The envelope: drawn see-through, for the building massing inside it or the study's values on it. */
  setSeeThrough?: (seeThrough: boolean) => void;
  /** The building massing: the label shown at the pointer for a hit on it, or null. */
  hoverLabel?: (intersection: THREE.Intersection) => string | null;
  storeyCount?: number;
  /** The study's values: paints the patches for *view*, which has the values and the points the layer was made for. */
  recolour?: (view: StudyView) => void;
  /** Inspect's surface orientation: the file and the surface a hit on one of its meshes landed on, or null. */
  fileAndSurfaceOf?: (intersection: THREE.Intersection) => { fileName: string; surface: number } | null;
  arrowCount?: number;
  /**
   * The targets of a Views criterion, the test surfaces: the text for what the *ray* (in the frame the layer is built in) meets first, or
   * null. A hit farther than *far* along the ray (metres) is left out: something nearer hides it.
   */
  hoverLabelAt?: (ray: { origin: Point3; direction: Point3 }, far?: number) => string | null;
  /** The test surfaces: cuts one part at a height (in its colour above, grey below), or none (null). */
  cutAt?: (cut: TestSurfacesCut | null) => void;
  /**
   * The band of the window of the features: reads *texture* as its grey picture from now on, or draws none (null, the eye inside a
   * building), the band itself unchanged.
   */
  setSkyline?: (texture: THREE.CubeTexture | null) => void;
  /**
   * The band of the window of the features: shows its grid, horizon line and grey picture near *direction* (from the eye, model
   * coordinates), or hides them (null), by changing uniforms only.
   */
  setPointer?: (direction: Point3 | null) => void;
  /**
   * The band of the window of the features: how many pixels across a square is on screen where the pointer points; the fine lines of the
   * grid fade out as that gets small (a uniform only).
   */
  setSquarePixels?: (pixels: number) => void;
}

export function layerHooks(object: THREE.Object3D): LayerHooks {
  return object.userData as LayerHooks;
}
