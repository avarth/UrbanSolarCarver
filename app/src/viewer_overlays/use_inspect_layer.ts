// The layer of Inspect: the orientation of the test surfaces.
import { useEffect, useEffectEvent, useMemo, useRef } from "react";
import type * as THREE from "three";
import { layerHooks } from "../viewer/layer_hooks";
import { inspectSurfacesLayer } from "../viewer/layers";
import type { ViewerScene } from "../viewer/scene";
import type { InspectView } from "./viewer_pane_types";

/** Return the orientation layer, or null if Inspect has no files to show. */
export function useInspectLayer(scene: ViewerScene | null, inspect: InspectView | null): THREE.Object3D | null {
  const files = inspect !== null && inspect.files.length > 0 ? inspect.files : null;
  const arrows = inspect?.arrows ?? false;
  return useMemo(() => scene && files && inspectSurfacesLayer(files, { arrows }), [scene, files, arrows]);
}

/**
 * Report the clicks on surfaces, and move the camera to the file asked for.
 *
 * Call it after the layers are given to the scene. While the user paints
 * distant features, a click belongs to the painting and is not reported.
 */
export function useInspectActions(scene: ViewerScene | null, inspect: InspectView | null, layer: THREE.Object3D | null, isPainting: boolean): void {
  const isInspecting = inspect !== null;
  const surfaceClicked = useEffectEvent((intersection: THREE.Intersection) => {
    const hit = layer && layerHooks(layer).fileAndSurfaceOf?.(intersection);
    if (hit) inspect?.onSurfaceClick(hit.fileName, hit.surface);
  });
  useEffect(() => {
    if (!scene || !isInspecting || isPainting) return;
    return scene.onLayerClick("inspect_surfaces", (intersection) => surfaceClicked(intersection));
  }, [scene, isInspecting, isPainting]);

  const frame = inspect?.frame ?? null;
  const request = frame?.request;
  const orbitsAboutFile = useRef(false);
  const frameFile = useEffectEvent(() => {
    if (!frame) return;
    scene?.frameBox(frame.min, frame.max);
    orbitsAboutFile.current = true;
  });
  useEffect(() => frameFile(), [scene, request]);
  useEffect(() => {
    if (isInspecting || !orbitsAboutFile.current) return;
    // The camera would keep turning about the file after Inspect closes.
    orbitsAboutFile.current = false;
    scene?.frameAll();
  }, [scene, isInspecting]);
}
