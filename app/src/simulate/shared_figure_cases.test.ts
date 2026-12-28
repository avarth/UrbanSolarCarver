// @vitest-environment node
// The figures of a result card on the same cases as `usc simulate` (tests/test_shared_cases.py): the file gives the figures.
import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { OPEN_COLUMN, type StudyStand } from "../viewer/study_values";
import type { StudyValues } from "../viewer/study_values_decoder";
import { VIEW_METHOD } from "../viewer/study_values_for_test";
import { seenWith } from "../viewer/viewpoint";
import { studyCardOf } from "./study_card";
import { viewStudyCardOf, WITHOUT_CONTEXT } from "./view_study_card";

interface Figures {
  mean: number;
  lost: number | null;
  at_target: number | null;
}

interface FigureCase {
  name: string;
  geometry: StudyStand;
  target?: number;
  on_geometry?: number;
  view_from?: "surfaces" | "building";
  settings?: Record<string, unknown>;
  values: Record<string, number[]>;
  standing?: Record<string, number[]>;
  covered?: number[];
  left_out?: number[];
  steep?: number[];
  figures: Record<string, Figures>;
}

const { cases } = JSON.parse(readFileSync("../tests/data/study_figure_cases.json", "utf8")) as { cases: FigureCase[] };

const WALL = [0, 0, 0, 1, 0, 0, 1, 0, 1, 0, 0, 1];
const arrays = (columns: Record<string, number[]>) => Object.fromEntries(Object.entries(columns).map(([name, values]) => [name, Float32Array.from(values)]));
const marks = (values: number[] | undefined) => (values === undefined ? undefined : Uint8Array.from(values));

function valuesOf(each: FigureCase): StudyValues {
  const columns = Object.keys(each.values), count = each.values[columns[0]].length;
  return {
    header: { frame: [0, 0, 0], point_count: count, columns, unit: "%", geometry: each.geometry, geometry_point_count: each.on_geometry ?? 0,
              ...(each.view_from === undefined ? {} : { view_from: each.view_from, method: VIEW_METHOD }) },
    quads: Float32Array.from(Array.from({ length: count }, () => WALL).flat()), values: arrays(each.values),
    standing: each.standing === undefined ? undefined : arrays(each.standing),
    covered: marks(each.covered), leftOut: marks(each.left_out), steep: marks(each.steep),
  };
}

/** The card's rows under the names of the file: "open" for the empty site, "faces" for the faces of the study's geometry. */
function figuresOf(each: FigureCase): Record<string, Figures> {
  const values = valuesOf(each), target = each.target ?? null;
  const nameOf = (stand: string) => (stand === "none" ? OPEN_COLUMN : stand);
  if (each.view_from !== undefined) {
    const { rows } = viewStudyCardOf(seenWith(values, each.settings)!, each.geometry, target, 0);
    return Object.fromEntries(rows.filter((row) => row.case !== WITHOUT_CONTEXT).map((row) => [
      each.view_from === "building" ? "faces" : nameOf(row.case),
      // The empty site is compared with the site without neighbors here, which `usc simulate` does not print
      { mean: row.mean, lost: row.case === "none" ? null : row.lost, at_target: row.shareAtTarget }]));
  }
  const { rows, building } = studyCardOf(values, each.geometry, target, 0);
  return Object.fromEntries([
    ...rows.map((row) => [nameOf(row.case), { mean: row.mean, lost: row.lost, at_target: row.shareAtTarget }]),
    ...(building === null ? [] : [["faces", { mean: building.figures.mean, lost: null, at_target: building.figures.shareAtTarget }]])]) as Record<string, Figures>;
}

test.each(cases.map((each) => [each.name, each] as const))("%s: the figures usc simulate prints", (_name, each) => {
  const figures = figuresOf(each);
  expect(Object.keys(figures)).toEqual(Object.keys(each.figures));
  for (const [name, expected] of Object.entries(each.figures)) {
    for (const key of ["mean", "lost", "at_target"] as const) {
      const [value, wanted] = [figures[name][key], expected[key]];
      if (wanted === null) expect(value, `${name} ${key}`).toBeNull();
      else expect(value, `${name} ${key}`).toBeCloseTo(wanted, 5);
    }
  }
});
