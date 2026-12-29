// The text at the pointer of the 3D pane: what the pointer is over.
import { useEffect, useEffectEvent } from "react";
import type * as THREE from "three";
import { messages } from "../messages";
import { layerHooks } from "../viewer/layer_hooks";
import { nearestMeshDistance } from "../viewer/layers";
import type { PointerRay, ViewerScene } from "../viewer/scene";
import { squareUnderRay } from "../viewer/view_band";
import { squareRanges } from "../viewer/view_squares";
import type { ViewLayers } from "./use_view_layers";
import type { ViewBandDrawing } from "./viewer_pane_types";

// Test surfaces lie on faces of the context. A set this far behind such a face
// is still named.
const SURROUNDINGS_TOLERANCE_METRES = 0.05;

interface Pointable {
  viewBand: ViewBandDrawing | null;
  band: ViewLayers["band"];
  /** False while the user paints. The painting then writes the text itself. */
  bandShown: boolean;
  northDegrees: number;
  targets: THREE.Object3D | null;
  targetsShown: boolean;
  surfaceSets: THREE.Object3D | null;
  surfaceSetsNamed: boolean;
  /** Shown context and terrain, which hide the sets behind them. */
  surroundings: readonly (THREE.Object3D | null)[];
}

/** Return the text for the square of the band under the ray, or null. */
function bandTextAt(ray: PointerRay, { viewBand, band, bandShown, northDegrees }: Pointable): string | null {
  const square = viewBand === null || !bandShown ? null : squareUnderRay(viewBand.band, ray, northDegrees);
  if (viewBand === null || square === null) return null;
  const key = `${square[0]},${square[1]}`;
  const feature = band.featureOfSquare.get(key);
  if (feature === undefined) return null;
  const { name, picked } = feature;
  const share = band.shades?.get(key);
  if (share !== undefined) return share === null ? messages.viewStillSeenNone : messages.viewStillSeenSquareLabel(name, share * 100);
  if (!picked) return viewBand.ofObstacles === true ? messages.viewBandNotBlockingLabel(name) : messages.viewBandNotKeptLabel(name);
  const { bearing, altitude } = squareRanges(square);
  return messages.viewBandSquareLabel(name, bearing[0], bearing[1], altitude[0], altitude[1]);
}

function targetTextAt(ray: PointerRay, { targets, targetsShown }: Pointable): string | null {
  return targets === null || !targetsShown ? null : layerHooks(targets).hoverLabelAt?.(ray) ?? null;
}

function surfaceSetTextAt(ray: PointerRay, { surfaceSets, surfaceSetsNamed, surroundings }: Pointable): string | null {
  if (surfaceSets === null || !surfaceSetsNamed) return null;
  const nearest = nearestMeshDistance(surroundings.filter((object): object is THREE.Object3D => object !== null), ray);
  return layerHooks(surfaceSets).hoverLabelAt?.(ray, nearest + SURROUNDINGS_TOLERANCE_METRES) ?? null;
}

/**
 * Write what the pointer is over: a square of the band, a target or a set.
 *
 * The first of the three that the pointer meets in this order is named. Call
 * the hook after the layers are given to the scene.
 */
export function usePointerText(scene: ViewerScene | null, pointable: Pointable): void {
  const pointedAt = useEffectEvent((ray: PointerRay | null) => {
    scene?.setPointerText(ray === null ? null : bandTextAt(ray, pointable) ?? targetTextAt(ray, pointable) ?? surfaceSetTextAt(ray, pointable));
  });
  const { viewBand, band: { stillSeen }, bandShown, northDegrees, targets, targetsShown, surfaceSets, surfaceSetsNamed } = pointable;
  // Each value in the list changes what lies under a still pointer. The text is
  // then cleared, because no pointer event comes to correct it.
  useEffect(() => {
    if (!scene || !(bandShown || targetsShown || surfaceSetsNamed)) return;
    const stop = scene.onPointerRay((ray) => pointedAt(ray));
    return () => {
      stop();
      scene.setPointerText(null);
    };
  }, [scene, bandShown, targetsShown, surfaceSetsNamed, viewBand, targets, surfaceSets, northDegrees, stillSeen]);
}
