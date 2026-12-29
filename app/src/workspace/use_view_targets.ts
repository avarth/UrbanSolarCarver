// The targets of the shown Views criterion as the main 3D view draws them (ViewerPane's *viewTargets*, shown with the Surface sets
// entry): the meshes of the surface sets it picks that are ticked, in its colour, and, once it is carved, the patches of its run (GET
// run/view-targets) with the share of each still seen. The service gives the patches in world coordinates; the view's frame has the
// project's local origin taken off.
import { useMemo } from "react";
import type { BufferGeometry } from "three";
import type { InputFileInfo, ViewLookAt, ViewTargetsResult } from "../api_client/client";
import { useKeyedValue } from "../hooks/use_keyed_value";
import type { Point3 } from "../viewer/local_origin";
import type { ViewTargets } from "../viewer_overlays/viewer_pane_types";

interface ViewTargetsOptions {
  /** What the shown criterion looks at; only a criterion that looks at targets has any to draw (and only in a mode the caller shows them in). */
  lookAt: ViewLookAt;
  criterionId: string;
  /** The criterion's colour ("#RRGGBB"). */
  colour: string;
  /** The file names of the sets it picks as targets. */
  files: readonly string[];
  /** The file names of the targets whose sets are ticked in the layer menu (the drawing's *targetFiles*). */
  shownFiles: readonly string[];
  /** The project's surface sets, which name each file for the view. */
  sets: readonly InputFileInfo[];
  /** The mesh of each surface set the view could read, by file name. */
  byFile: Record<string, BufferGeometry>;
  /** The run's patches for the criterion; null before it is carved. */
  result: ViewTargetsResult | null;
  origin: Point3;
}

/**
 * The targets to draw, or null when the criterion looks at features or none of its picks has a mesh. The parts and the patches are
 * those of the ticked targets only; the patches of a file that is no longer a set of the project, or that name no file, have no tick and stay.
 */
export function viewTargetsOf({ lookAt, criterionId, colour, files, shownFiles, sets, byFile, result, origin }: ViewTargetsOptions): ViewTargets | null {
  if (lookAt !== "targets") return null;
  const picksDrawn = files.filter((file) => Object.hasOwn(byFile, file));
  if (picksDrawn.length === 0) return null;
  const parts = picksDrawn.filter((file) => shownFiles.includes(file)).map((file) => {
    const set = sets.find((candidate) => candidate.name === file);
    return { name: set?.shown_name ?? file, file, colour, geometry: byFile[file] };
  });
  const shown = (file: string | null) => file === null || shownFiles.includes(file) || !sets.some((set) => set.name === file);
  const shades = result?.targets.filter(({ file }) => shown(file)).map(({ file, name, quads, still_seen }) => ({
    name, file, quads: quads.map((quad) => quad.map(([x, y, z]) => [x - origin[0], y - origin[1], z - origin[2]])), shares: still_seen,
  }));
  return { parts, criterionId, ...(shades === undefined ? {} : { shades }) };
}

/** viewTargetsOf, the same object while its inputs are the same. */
export function useViewTargets(options: ViewTargetsOptions): ViewTargets | null {
  const files = useKeyedValue(options.files, options.files.join("|"));
  const shownFiles = useKeyedValue(options.shownFiles, options.shownFiles.join("|"));
  const origin = useKeyedValue(options.origin, options.origin.join(","));
  const { lookAt, criterionId, colour, sets, byFile, result } = options;
  return useMemo(() => viewTargetsOf({ lookAt, criterionId, colour, files, shownFiles, sets, byFile, result, origin }),
                 [lookAt, criterionId, colour, files, shownFiles, sets, byFile, result, origin]);
}
