// What the 3D view draws of the project's surface sets: each set as the criterion in question uses it (surface_set_drawing.ts), the
// layer menu's tick of each, and the set whose row is pointed at in a list (design/surface-set-hover.md).
import { useState } from "react";
import type { BufferGeometry } from "three";
import type { CriterionEntry, InputFileInfo } from "../api_client/client";
import { surfaceSetDrawingOf } from "../steps/surface_set_drawing";
import type { PointedSet, SurfaceSetsDrawing } from "../viewer_overlays/ViewerPane";

const NO_MESHES: Record<string, BufferGeometry> = {};

/**
 * The surface sets *sets* as *criterion* (the criterion in question; null when there is none) uses them, joined from the meshes
 * *byFile*, and the change of their ticks. The ticks are kept here by file name, so a change of criterion or of step leaves them as
 * they are; they are not saved. A set no longer among *sets* takes its tick with it: a new set under the same file name starts shown.
 * *pointedSet* is the set whose row is pointed at (pointSurfaceSet), whatever its tick; null when no row is, when the set is no longer
 * among *sets*, or when it has no mesh. Pointing is kept apart from the drawing, so it never makes the test surfaces layer again.
 */
export function useSurfaceSetDrawing(sets: InputFileInfo[], criterion: CriterionEntry | null, byFile: Record<string, BufferGeometry>): {
  surfaceSets: SurfaceSetsDrawing;
  setSurfaceSetsShown: (files: readonly string[], shown: boolean) => void;
  pointedSet: PointedSet | null;
  pointSurfaceSet: (file: string | null) => void;
} {
  const [hidden, setHidden] = useState<ReadonlySet<string>>(new Set());
  const [pointedFile, pointSurfaceSet] = useState<string | null>(null);
  // Each change starts from the one before: the layer menu shows a set alone with two in one handler (the others off, then that one on).
  const setSurfaceSetsShown = (files: readonly string[], shown: boolean) => setHidden((current) => {
    const next = new Set(current);
    for (const file of files) {
      if (shown) next.delete(file);
      else next.add(file);
    }
    return next;
  });
  const hiddenOfSets = new Set([...hidden].filter((file) => sets.some((set) => set.name === file)));
  if (hiddenOfSets.size !== hidden.size) setHidden(hiddenOfSets);
  // A pointed set that is removed is forgotten: its row left without saying so, and the set may come back (Undo) with nobody pointing at it
  if (pointedFile !== null && !sets.some((set) => set.name === pointedFile)) pointSurfaceSet(null);
  // What the drawing holds, not the objects it is made from: the rows (each set's name, use and tick) and the criterion's name and
  // colour. The meshes are left out of this reading, which makes none.
  const { rows, criterion: inQuestion } = surfaceSetDrawingOf(sets, criterion, hiddenOfSets, NO_MESHES);
  const key = JSON.stringify([rows, inQuestion]);
  // The drawing is kept until the key or the meshes change: its geometries are new on each call, and the view makes its layer again
  // for new ones (the cut, which moves in place, would be lost with it).
  const newDrawing = () => ({ key, byFile, surfaceSets: surfaceSetDrawingOf(sets, criterion, hiddenOfSets, byFile) });
  const [drawing, setDrawing] = useState(newDrawing);
  if (drawing.key !== key || drawing.byFile !== byFile) setDrawing(newDrawing());
  const pointedIsDrawable = pointedFile !== null && sets.some((set) => set.name === pointedFile) && Object.hasOwn(byFile, pointedFile);
  const pointedSet = pointedIsDrawable ? { file: pointedFile, geometry: byFile[pointedFile] } : null;
  return { surfaceSets: drawing.surfaceSets, setSurfaceSetsShown, pointedSet, pointSurfaceSet };
}
