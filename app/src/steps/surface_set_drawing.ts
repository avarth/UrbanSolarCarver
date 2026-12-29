// What each surface set is for the criterion in question, and the meshes the 3D view draws from it:
// one row per set, and the shown sets joined by use. The uses are the criterion's current choices, not those of its last run: the Out of
// date mark says that the two differ.
import type * as THREE from "three";
import type { CriterionEntry, InputFileInfo } from "../api_client/client";
import type { JoinedFile, SetUse, SurfaceSetRow, SurfaceSetsDrawing } from "../viewer_overlays/viewer_pane_types";
import { joinedGeometryOf } from "./input_meshes";

/** The view targets *criterion* looks at: none unless it is a Views criterion looking at targets (the picks of the other kind are
 * kept in the entry, to restore when it switches back, but nothing uses them). */
function viewTargetsOf(criterion: CriterionEntry): ReadonlySet<string> {
  const looksAtTargets = criterion.settings?.mode === "view" && criterion.view_look_at === "targets";
  return new Set(looksAtTargets ? criterion.view_target_files ?? [] : []);
}

/** The triangles of a mesh, indexed or not. */
function trianglesOf(geometry: THREE.BufferGeometry): number {
  return (geometry.index?.count ?? geometry.getAttribute("position").count) / 3;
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
  // The files joined in a geometry, in the order joinedGeometryOf joins them: those of *use* that have a mesh
  const joinedFiles = (use: SetUse): JoinedFile[] => shownFiles(use).filter((file) => Object.hasOwn(byFile, file))
    .map((file) => ({ file, triangles: trianglesOf(byFile[file]) }));
  return {
    rows,
    criterion: criterion === null ? null : { id: criterion.id, name: criterion.name, colour: criterion.colour },
    used: joinedGeometryOf(byFile, shownFiles("test_surface")),
    unused: joinedGeometryOf(byFile, shownFiles("unused")),
    plain: joinedGeometryOf(byFile, shownFiles("plain")),
    targetFiles: shownFiles("view_target"),
    joinedFiles: { used: joinedFiles("test_surface"), unused: joinedFiles("unused"), plain: joinedFiles("plain") },
  };
}
