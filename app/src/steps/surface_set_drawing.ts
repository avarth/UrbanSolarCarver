// What each surface set is for the criterion in question, and the meshes the 3D view draws from it (design/geometry-visibility.md,
// "Design" and "How a set is drawn"): one row per set, and the shown sets joined by use.
import type * as THREE from "three";
import type { CriterionEntry, InputFileInfo } from "../api_client/client";
import { joinedGeometryOf } from "./input_meshes";

/** How the criterion in question uses a set. "plain": there is no criterion in question. */
export type SetUse = "test_surface" | "view_target" | "unused" | "plain";

export interface SurfaceSetRow {
  file: string;
  /** The name the app shows for the set. */
  name: string;
  use: SetUse;
  shown: boolean;
}

export interface SurfaceSetsDrawing {
  /** The sets, in the order of the sets given. */
  rows: SurfaceSetRow[];
  /** The criterion in question; null when there is none. */
  criterion: { id: string; name: string; colour: string } | null;
  /** The shown test surfaces of the criterion, joined. */
  used: THREE.BufferGeometry | null;
  /** The shown sets the criterion does not use, joined. */
  unused: THREE.BufferGeometry | null;
  /** Every shown set, joined, when there is no criterion in question. */
  plain: THREE.BufferGeometry | null;
  /** The shown view targets of the criterion, in the order of the sets given. */
  targetFiles: string[];
}

/** The view targets *criterion* looks at: none unless it is a Views criterion looking at targets (the picks of the other kind are
 * kept in the entry, to restore when it switches back, but nothing uses them). */
function viewTargetsOf(criterion: CriterionEntry): ReadonlySet<string> {
  const looksAtTargets = criterion.settings?.mode === "view" && criterion.view_look_at === "targets";
  return new Set(looksAtTargets ? criterion.view_target_files ?? [] : []);
}

/**
 * How *criterion* uses each of *sets*, and the shown sets joined by use. A set in both the test surfaces and the view targets is a
 * test surface. *hidden* holds the files whose tick is off: they keep their row and leave the meshes and the target files. A set
 * without a mesh (not loaded, or unreadable) is listed and left out of the meshes.
 */
export function surfaceSetDrawingOf(sets: readonly InputFileInfo[], criterion: CriterionEntry | null, hidden: ReadonlySet<string>,
                                    byFile: Record<string, THREE.BufferGeometry>): SurfaceSetsDrawing {
  const testSurfaces = new Set(criterion?.test_surface_files ?? []);
  const targets = criterion === null ? new Set<string>() : viewTargetsOf(criterion);
  const useOf = (file: string): SetUse => {
    if (criterion === null) return "plain";
    if (testSurfaces.has(file)) return "test_surface";
    return targets.has(file) ? "view_target" : "unused";
  };
  const rows: SurfaceSetRow[] = sets.map((set) => ({ file: set.name, name: set.shown_name ?? set.name, use: useOf(set.name), shown: !hidden.has(set.name) }));
  const shownFiles = (use: SetUse) => rows.filter((row) => row.shown && row.use === use).map((row) => row.file);
  return {
    rows,
    criterion: criterion === null ? null : { id: criterion.id, name: criterion.name, colour: criterion.colour },
    used: joinedGeometryOf(byFile, shownFiles("test_surface")),
    unused: joinedGeometryOf(byFile, shownFiles("unused")),
    plain: joinedGeometryOf(byFile, shownFiles("plain")),
    targetFiles: shownFiles("view_target"),
  };
}
