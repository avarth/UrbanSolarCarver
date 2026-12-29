// The layer of a study's values, in Simulate.
import { useEffect, useEffectEvent, useMemo } from "react";
import type * as THREE from "three";
import { layerHooks } from "../viewer/layer_hooks";
import { studyValuesLayer } from "../viewer/layers";
import type { Point3 } from "../viewer/local_origin";
import type { ViewerScene } from "../viewer/scene";
import type { StudyView } from "../viewer/study_values";
import { patchCorners } from "../viewer/study_values_decoder";

interface StudyLayer {
  /** The study, if it has values in the column shown. */
  drawn: StudyView | null;
  object: THREE.Object3D | null;
}

/** Return the patches of the study, without their colours. */
export function useStudyLayer(scene: ViewerScene | null, study: StudyView | null, origin: Point3): StudyLayer {
  const values = study?.values ?? null;
  const corners = useMemo(() => (values === null ? null : patchCorners(values, origin)), [values, origin]);
  const drawn = study !== null && study.values.values[study.column] !== undefined ? study : null;
  const isDrawn = drawn !== null;
  const object = useMemo(() => (scene && isDrawn && corners ? studyValuesLayer(corners) : null), [scene, isDrawn, corners]);
  return { drawn, object };
}

/**
 * Paint the patches, and again when the column, the range or the colours change.
 *
 * Call it after the layers are given to the scene.
 */
export function usePaintedStudy(scene: ViewerScene | null, { drawn, object }: StudyLayer): void {
  const { colourBy, range: [low, high] = [], palette, column, marked } = drawn ?? {};
  const paint = useEffectEvent(() => {
    if (drawn === null || object === null) return;
    layerHooks(object).recolour?.(drawn);
    scene?.redraw();
  });
  useEffect(() => paint(), [object, column, colourBy, low, high, palette, marked]);
}
