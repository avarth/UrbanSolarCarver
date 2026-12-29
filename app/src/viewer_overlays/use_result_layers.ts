// The layers of the runs' results: the voxels, the envelope and the massing.
import { useMemo } from "react";
import type * as THREE from "three";
import { useKeyedValue } from "../hooks/use_keyed_value";
import { carvedVoxelsByCriterion } from "../viewer/carved_by_criterion_decoder";
import { colourToken } from "../viewer/colour_scales";
import {
  buildingMassingLayer, carvedByCriterionLayer, carvedVoxelsLayer, envelopeLayer, keptColumnTops, keptVoxelColouring, keptVoxelsLayer, massingOutsideLayer,
  massingReceivedLayer, massingRoomLayer, skippedSurfacesLayer, splitScorePoints, volumeOutline, type VolumeOutline,
} from "../viewer/layers";
import type { Point3 } from "../viewer/local_origin";
import type { ViewerScene } from "../viewer/scene";
import { voxelCentres } from "../viewer/score_points_decoder";
import type { CriterionSwatch, ViewerResults } from "./viewer_pane_types";

const EMPTY_OUTLINE: VolumeOutline = { segments: new Float32Array(0), outwardNormals: new Float32Array(0) };

/** What the kept voxels are coloured by. */
export interface KeptVoxelScale {
  /** Whether the values are heights in metres, as under "Whole view". */
  heights: boolean;
  /** In the unit of the values. */
  cutoff: number;
  /** Whether all kept voxels have one colour, because there is no range. */
  oneColour: boolean;
}

interface VoxelLayers {
  kept: THREE.Object3D | null;
  carved: THREE.Object3D | null;
  /** Whether there are voxels to draw. */
  available: boolean;
  /** Null without a carving. */
  scale: KeptVoxelScale | null;
}

/** Return the kept and the carved voxels of the shown criterion. */
export function useVoxelLayers(scene: ViewerScene | null, { scorePoints, carving }: ViewerResults, origin: Point3, maxVolume: THREE.BufferGeometry | null): VoxelLayers {
  // Only the rule "Whole view" gives a curve against the height or a count of
  // the test points.
  const heights = carving?.view?.curve?.against === "height_m" || carving?.view?.counted != null;
  const heightAsked = carving !== null && heights ? (carving.view?.counted?.from_m ?? carving.threshold_value) : null;
  const colouring = useMemo(() => (scorePoints === null || carving === null ? null : keptVoxelColouring(scorePoints, carving.threshold_value, heightAsked)),
                            [scorePoints, carving, heightAsked]);
  // Score points without a mask come from a run without a carving.
  // They are not drawn.
  const voxels = useMemo(() => {
    if (scorePoints === null || scorePoints.kept === null || carving === null || colouring === null) return null;
    return splitScorePoints(scorePoints, voxelCentres(scorePoints.header, scorePoints.indices, origin), colouring.values);
  }, [scorePoints, carving, origin, colouring]);
  const outline = useMemo(() => (maxVolume ? volumeOutline(maxVolume) : EMPTY_OUTLINE), [maxVolume]);
  const kept = useMemo(() => scene && voxels && carving && scorePoints && colouring && keptVoxelsLayer({
    voxels: voxels.kept, voxelSize: scorePoints.header.voxel_size, colourRange: colouring.range, voxelCount: carving.voxels_kept,
  }), [scene, voxels, carving, scorePoints, colouring]);
  const carved = useMemo(() => scene && voxels && carving && scorePoints && carvedVoxelsLayer({
    voxels: voxels.carved, voxelSize: scorePoints.header.voxel_size, voxelCount: carving.voxels_removed, outline, keptTopAt: keptColumnTops(scorePoints, origin),
  }), [scene, voxels, carving, scorePoints, outline, origin]);
  return {
    kept, carved, available: voxels !== null,
    scale: carving === null ? null : { heights, cutoff: heightAsked ?? carving.threshold_value, oneColour: colouring?.range === null },
  };
}

interface CarvedByCriterionLayer {
  object: THREE.Object3D | null;
  /** One voxel in this many is drawn. */
  thinningStep: number;
}

/**
 * Return the carved voxels in the colour of the criterion that removed them.
 *
 * The layer can hold a million cubes and starts hidden. It is built only while
 * `shown`.
 */
export function useCarvedByCriterionLayer(scene: ViewerScene | null, carvedByCriterion: ViewerResults["carvedByCriterion"], criteria: readonly CriterionSwatch[],
                                          origin: Point3, shown: boolean): CarvedByCriterionLayer {
  const voxels = useMemo(() => (carvedByCriterion !== null && shown ? carvedVoxelsByCriterion(carvedByCriterion, origin) : null), [carvedByCriterion, shown, origin]);
  const listedColours = carvedByCriterion === null ? [] : carvedByCriterion.criterionIds.map((id) => criteria.find((entry) => entry.id === id)?.colour ?? colourToken("carved"));
  const colours = useKeyedValue(listedColours, listedColours.join(","));
  const object = useMemo(() => scene && carvedByCriterion && voxels && carvedByCriterionLayer({ voxels, colours, voxelSize: carvedByCriterion.voxelSize }),
                         [scene, carvedByCriterion, voxels, colours]);
  return { object, thinningStep: voxels?.thinningStep ?? 1 };
}

interface BuiltLayers {
  skippedSurfaces: THREE.Object3D | null;
  envelope: THREE.Object3D | null;
  massing: THREE.Object3D | null;
  massingRoom: THREE.Object3D | null;
  massingReceived: THREE.Object3D | null;
  massingOutside: THREE.Object3D | null;
}

/** Return the envelope, the parts of the massing and the skipped surfaces. */
export function useBuiltLayers(scene: ViewerScene | null, results: ViewerResults, origin: Point3): BuiltLayers {
  const { skippedSurfaces, envelope, massing, massingRoom, massingReceived, massingOutside } = results;
  return {
    skippedSurfaces: useMemo(() => scene && skippedSurfaces && skippedSurfacesLayer(skippedSurfaces.surfaces, origin), [scene, skippedSurfaces, origin]),
    envelope: useMemo(() => scene && envelope && envelopeLayer(envelope.clone()), [scene, envelope]),
    massing: useMemo(() => scene && massing && buildingMassingLayer(massing.clone()), [scene, massing]),
    massingOutside: useMemo(() => (scene && massingOutside ? massingOutsideLayer(massingOutside.clone()) : null), [scene, massingOutside]),
    massingRoom: useMemo(() => (scene && massingRoom ? massingRoomLayer(massingRoom.clone()) : null), [scene, massingRoom]),
    massingReceived: useMemo(() => (scene && massingReceived ? massingReceivedLayer(massingReceived.clone()) : null), [scene, massingReceived]),
  };
}
