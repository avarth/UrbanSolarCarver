// The layers of the project's inputs: the volumes, the surface sets, the
// context and the terrain.
//
// Each layer gets a copy of its geometry, because the scene disposes a layer's
// objects when it replaces the layer.
import { useEffect, useMemo } from "react";
import type * as THREE from "three";
import { messages } from "../messages";
import { layerHooks } from "../viewer/layer_hooks";
import {
  baseVolumeLayer, contextLayer, maxVolumeLayer, setHighlightLayer, terrainLayer, testSurfacesLayer, type SetLabel, type TestSurfacesPart,
} from "../viewer/layers";
import type { ViewerScene } from "../viewer/scene";
import type { JoinedFile, SurfaceSetsDrawing, ViewerPaneProps } from "./viewer_pane_types";

/**
 * Return one part for each way the criterion uses the sets, or null.
 *
 * Used sets take the criterion's colour and unused ones are faint. Without a
 * criterion every set has the accent colour. The view targets of a criterion
 * are not here: they have a layer of their own.
 */
function surfaceSetParts({ used, unused, plain, joinedFiles, rows, criterion }: SurfaceSetsDrawing): TestSurfacesPart[] {
  const labelsOf = (files: readonly JoinedFile[]): SetLabel[] => files.map(({ file, triangles }) => {
    const row = rows.find((candidate) => candidate.file === file)!;
    return { label: messages.surfaceSetUse(row.name, row.use, criterion?.name ?? null), triangles };
  });
  const parts: TestSurfacesPart[] = [];
  if (used !== null) parts.push({ name: "used", colour: criterion?.colour ?? null, geometry: used.clone(), labels: labelsOf(joinedFiles.used) });
  if (unused !== null) parts.push({ name: "unused", colour: null, geometry: unused.clone(), faint: true, labels: labelsOf(joinedFiles.unused) });
  if (plain !== null) parts.push({ name: "plain", colour: null, geometry: plain.clone(), labels: labelsOf(joinedFiles.plain) });
  return parts;
}

type Inputs = Required<Pick<ViewerPaneProps,
  "maxVolume" | "baseVolume" | "maxVolumeAppearance" | "surfaceSets" | "testSurfacesCut" | "pointedSet" | "pointedShape" | "context" | "terrain">>;

interface InputLayers {
  maxVolume: THREE.Object3D | null;
  baseVolume: THREE.Object3D | null;
  surfaceSets: THREE.Object3D | null;
  /** Set, site or block whose row the user points at. */
  highlight: THREE.Object3D | null;
  context: THREE.Object3D | null;
  terrain: THREE.Object3D | null;
  /** Whether a part of the test surfaces is drawn grey below the cut. */
  isCut: boolean;
}

export function useInputLayers(scene: ViewerScene | null, inputs: Inputs): InputLayers {
  const { maxVolume, baseVolume, maxVolumeAppearance, surfaceSets, testSurfacesCut, pointedSet, pointedShape, context, terrain } = inputs;
  const maxVolumeObject = useMemo(() => scene && maxVolume && maxVolumeLayer(maxVolume.clone(), maxVolumeAppearance), [scene, maxVolume, maxVolumeAppearance]);
  const baseVolumeObject = useMemo(() => scene && baseVolume && baseVolumeLayer(baseVolume.clone(), maxVolumeAppearance), [scene, baseVolume, maxVolumeAppearance]);
  const contextObject = useMemo(() => scene && context && contextLayer(context.clone()), [scene, context]);
  const terrainObject = useMemo(() => scene && terrain && terrainLayer(terrain.clone()), [scene, terrain]);

  const surfaceSetsObject = useMemo(() => {
    if (scene === null) return null;
    const parts = surfaceSetParts(surfaceSets);
    return parts.length > 0 ? testSurfacesLayer(parts) : null;
  }, [scene, surfaceSets]);
  // The highlight has a slot of its own, so the surface sets are not rebuilt
  // as the pointer moves from row to row.
  const pointedGeometry = pointedSet?.geometry ?? pointedShape;
  const highlightObject = useMemo(() => scene && pointedGeometry && setHighlightLayer(pointedGeometry.clone()), [scene, pointedGeometry]);

  // The cut moves two clipping planes, so the layer is not rebuilt while the
  // user drags the height.
  const cutZ = testSurfacesCut !== null && testSurfacesCut.groupId === surfaceSets.criterion?.id ? testSurfacesCut.z : null;
  useEffect(() => {
    if (surfaceSetsObject === null) return;
    layerHooks(surfaceSetsObject).cutAt?.(cutZ === null ? null : { part: "used", z: cutZ });
    scene?.redraw();
  }, [scene, surfaceSetsObject, cutZ]);

  return {
    maxVolume: maxVolumeObject, baseVolume: baseVolumeObject, surfaceSets: surfaceSetsObject, highlight: highlightObject, context: contextObject,
    terrain: terrainObject, isCut: cutZ !== null && surfaceSets.used !== null,
  };
}
