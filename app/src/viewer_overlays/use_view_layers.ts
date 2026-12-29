// The layers of the views: the band of distant features and the view targets.
//
// With a carving, both can show how much of each square or patch is still seen,
// in place of the features and the outlines. One choice, kept for each
// criterion, serves both.
import { useMemo, useState } from "react";
import type * as THREE from "three";
import { viewBandLayer, viewTargetsLayer, type BandFeature } from "../viewer/layers";
import type { ViewerScene } from "../viewer/scene";
import type { ViewBandDrawing, ViewTargets } from "./viewer_pane_types";

const NO_FEATURES: BandFeature[] = [];

const hasSquares = (features: readonly BandFeature[] | undefined): boolean => features?.some(({ squares }) => squares.length > 0) ?? false;

/** Feature of a square of the band. */
interface SquareFeature {
  name: string;
  /** False for a feature drawn fainter. */
  picked: boolean;
}

export interface ViewLayers {
  band: {
    object: THREE.Object3D | null;
    /** Whether the band is drawn, or would be if the shown features had squares. */
    available: boolean;
    /** Features by "column,row" of their squares. */
    featureOfSquare: ReadonlyMap<string, SquareFeature>;
    /** Share of each square still seen, while "View remaining" is shown. */
    shades: ReadonlyMap<string, number | null> | undefined;
    /** Whether the user can choose "View remaining". */
    stillSeenOffered: boolean;
    stillSeen: boolean;
  };
  targets: {
    object: THREE.Object3D | null;
    available: boolean;
    stillSeenOffered: boolean;
    stillSeen: boolean;
  };
  chooseStillSeen: (stillSeen: boolean) => void;
}

/**
 * Return the band and the targets as the user chose to see them.
 *
 * @param paintedBand - The band that the painter draws. Undefined while the
 *   user does not paint, null until the painter has drawn one.
 */
export function useViewLayers(scene: ViewerScene | null, viewBand: ViewBandDrawing | null, viewTargets: ViewTargets | null, northDegrees: number,
                              paintedBand: THREE.Object3D | null | undefined): ViewLayers {
  const isPainting = paintedBand !== undefined;
  const [stillSeenOfCriterion, setStillSeenOfCriterion] = useState<Readonly<Record<string, boolean>>>({});
  const criterionId = viewBand?.criterionId ?? viewTargets?.criterionId ?? "";
  const stillSeenChosen = !isPainting && stillSeenOfCriterion[criterionId] === true;

  const targetsOfferStillSeen = viewTargets?.shades !== undefined;
  const targetsStillSeen = stillSeenChosen && targetsOfferStillSeen;
  const targetShades = targetsStillSeen ? viewTargets!.shades : undefined;
  // A patch can belong to a file that is gone from the project. It is drawn
  // although no target has an outline.
  const targetsAvailable = viewTargets !== null && (viewTargets.parts.length > 0 || (targetShades !== undefined && targetShades.length > 0));
  const targetsObject = useMemo(() => (scene && targetsAvailable && viewTargets ? viewTargetsLayer(viewTargets.parts, { shades: targetShades }) : null),
                                [scene, targetsAvailable, viewTargets, targetShades]);

  const bandOffersStillSeen = viewBand?.runFeatures !== undefined && viewBand.shades !== undefined;
  const bandStillSeen = stillSeenChosen && bandOffersStillSeen;
  // "View remaining" shows the squares of the run, not the features as they are
  // after later edits.
  const features = useMemo(() => {
    if (viewBand === null) return NO_FEATURES;
    return bandStillSeen ? viewBand.runFeatures! : [...viewBand.features, ...(viewBand.unpicked ?? NO_FEATURES)];
  }, [viewBand, bandStillSeen]);
  const fainterIds = useMemo(() => (bandStillSeen ? undefined : viewBand?.unpicked?.map(({ id }) => id)), [viewBand, bandStillSeen]);
  const bandShades = bandStillSeen ? viewBand!.shades : undefined;
  // The band counts as available while any of its features has squares, also
  // when the shown ones have none. The user can then still switch back.
  const bandAvailable = isPainting || (viewBand !== null && (hasSquares(viewBand.features) || hasSquares(viewBand.unpicked) || hasSquares(viewBand.runFeatures)));
  const bandHasSquares = hasSquares(features);
  const bandObject = useMemo(() => (scene && !isPainting && bandAvailable && bandHasSquares && viewBand
    ? viewBandLayer(features, viewBand.band, northDegrees, { spotlight: false, activeId: viewBand.activeId, shades: bandShades, fainterIds }) : null),
  [scene, isPainting, bandAvailable, bandHasSquares, viewBand, features, bandShades, fainterIds, northDegrees]);
  const featureOfSquare = useMemo(() => new Map((bandAvailable ? features : NO_FEATURES).flatMap(({ id, name, squares }) => squares.map(([column, row]) =>
    [`${column},${row}`, { name, picked: !(fainterIds?.includes(id) ?? false) }] as const))), [bandAvailable, features, fainterIds]);

  return {
    band: { object: isPainting ? paintedBand : bandObject, available: bandAvailable, featureOfSquare, shades: bandShades, stillSeenOffered: bandOffersStillSeen, stillSeen: bandStillSeen },
    targets: { object: targetsObject, available: targetsAvailable, stillSeenOffered: targetsOfferStillSeen, stillSeen: targetsStillSeen },
    chooseStillSeen: (stillSeen) => setStillSeenOfCriterion((choices) => ({ ...choices, [criterionId]: stillSeen })),
  };
}
