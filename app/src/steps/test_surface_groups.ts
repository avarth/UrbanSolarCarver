// The test surfaces the 3D view draws, by criterion: each criterion's files joined into one mesh, in the criterion's colour.
import type * as THREE from "three";
import type { CriterionEntry } from "../api_client/client";
import { joinedGeometryOf } from "./input_meshes";

/** The test surfaces of one criterion, as the 3D view drew them before the Layers menu listed the sets one by one. */
export interface TestSurfaceGroup {
  id: string;
  name: string;
  colour: string | null;        // "#RRGGBB"; null: the accent colour (a project that lists no criteria)
  off: boolean;                 // the criterion is switched off
  shown: boolean;
  geometry: THREE.BufferGeometry | null;
}

/** The id of the group of the sets no criterion uses. */
export const UNUSED_SETS = "unused_sets";
const UNUSED_SETS_NAME = "Test surfaces no criterion uses";

/**
 * The criterion each drawn file belongs to, by file name. A file several criteria list belongs to the selected criterion when it
 * lists it and its toggle is on, else to the first criterion in chain order that lists it and whose toggle is on (*hidden*: the ids of
 * the criteria whose toggle is off); a file whose criteria are all hidden, and a stored file no criterion lists, has no owner.
 */
export function testSurfaceOwners(criteria: readonly CriterionEntry[], selectedId: string | null, hidden: ReadonlySet<string>): Map<string, string> {
  const shownCriteria = criteria.filter((criterion) => !hidden.has(criterion.id));
  const selected = shownCriteria.find((criterion) => criterion.id === selectedId);
  const owners = new Map<string, string>();
  for (const criterion of selected === undefined ? shownCriteria : [selected, ...shownCriteria]) {
    for (const file of criterion.test_surface_files ?? []) {
      if (!owners.has(file)) owners.set(file, criterion.id);
    }
  }
  return owners;
}

/** The surface sets *criterion* looks at as view targets: none unless it is a Views criterion looking at targets (the picks of
 * the other kind are kept in the entry, to restore when it switches back, but nothing uses them). */
function targetFilesOf(criterion: CriterionEntry): string[] {
  const looksAtTargets = criterion.settings?.mode === "view" && criterion.view_look_at === "targets";
  return looksAtTargets ? criterion.view_target_files ?? [] : [];
}

/**
 * One group per criterion, in chain order, holding the files it owns (see testSurfaceOwners). The groups of a project that lists no
 * criteria are one group of *allFiles*, without a colour.
 */
export function testSurfaceGroupsOf(criteria: readonly CriterionEntry[], selectedId: string | null, hidden: ReadonlySet<string>,
                                    byFile: Record<string, THREE.BufferGeometry>, allFiles: THREE.BufferGeometry | null): TestSurfaceGroup[] {
  if (criteria.length === 0) return [{ id: "", name: "", colour: null, off: false, shown: true, geometry: allFiles }];
  const owners = testSurfaceOwners(criteria, selectedId, hidden);
  const groups: TestSurfaceGroup[] = criteria.map((criterion) => {
    const files = (criterion.test_surface_files ?? []).filter((file) => owners.get(file) === criterion.id);
    return { id: criterion.id, name: criterion.name, colour: criterion.colour, off: criterion.bypassed, shown: !hidden.has(criterion.id),
             geometry: joinedGeometryOf(byFile, files) };
  });
  // The sets no criterion uses (a set stays in the project until it is removed): drawn without a colour, under their own toggle. A
  // set a Views criterion looks at as a target is used too, though not as a test surface: the Targets layer draws it.
  const listed = new Set(criteria.flatMap((criterion) => [...(criterion.test_surface_files ?? []), ...targetFilesOf(criterion)]));
  const unused = Object.keys(byFile).filter((file) => !listed.has(file));
  if (unused.length > 0) {
    groups.push({ id: UNUSED_SETS, name: UNUSED_SETS_NAME, colour: null, off: false, shown: !hidden.has(UNUSED_SETS), geometry: hidden.has(UNUSED_SETS) ? null : joinedGeometryOf(byFile, unused) });
  }
  return groups;
}
