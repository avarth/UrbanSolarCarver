import { expect, test } from "vitest";
import type { StudiesReply } from "../api_client/client";
import { project } from "../workspace/project_workspace_for_test";
import type { StudyValues } from "../viewer/study_values_decoder";
import { gatherReportInput, type ReportContext, type ReportSources } from "./gather_report";

const BUILT = { preprocessing: "current", thresholding: "current", exporting: "current", massing: "missing" } as const;
const VALUES: StudyValues = {
  header: { frame: [0, 0, 0], point_count: 2, columns: ["open", "max_volume"], unit: "h", geometry: "max_volume", geometry_point_count: 0 },
  quads: new Float32Array(24), values: { open: Float32Array.from([4, 4]), max_volume: Float32Array.from([2, 4]) },
};
const study = (id: string, name: string, state: string) => ({
  entry: { id, name, colour: "#123456", metric: "sun_hours", settings: {}, test_surface_files: ["surfaces.obj"] }, state, geometries: ["max_volume"],
});
const STUDIES = { studies: [study("1", "Sun on the square", "current"), study("2", "Old study", "current"), study("3", "Not run", "not_run")],
                  metrics: [{ name: "sun_hours", label: "Sun hours", unit: "h", needs_epw: false, sun_position_only: true }] } as unknown as StudiesReply;
const sources = (overrides: Partial<ReportSources> = {}): ReportSources => ({
  project: async () => project(BUILT),
  summary: async () => null,
  studies: async () => STUDIES,
  studyValues: async (id) => { if (id === "2") throw new Error("404"); return VALUES; },
  version: async () => "0.12.3",
  ...overrides,
});
const CONTEXT: ReportContext = {
  stages: BUILT, runInProgress: false, develop: null, drawnSites: null, north: 0, written: new Date(2026, 11, 17),
  word: () => ({ settingsLine: "21 Dec, 7 to 19 h", ruleLine: "Carve 70 %" }), sharedSettings: [],
};

test("each study with its card, one whose values fail without a card, one not run without fetching its values", async () => {
  const fetched: string[] = [];
  const input = await gatherReportInput(sources({ studyValues: async (id) => { fetched.push(id); if (id === "2") throw new Error("404"); return VALUES; } }), CONTEXT);
  expect(fetched).toEqual(["1", "2"]);
  expect(input.studies.map((each) => [each.name, each.measures, each.card === null])).toEqual(
    [["Sun on the square", "Sun hours", false], ["Old study", "Sun hours", true], ["Not run", "Sun hours", true]]);
  expect(input.studies[0].card!.surroundings!.keptShare).toBeCloseTo(0.75);
});

test("the project's location, weather file, site and criteria, worded as the cards word them", async () => {
  const input = await gatherReportInput(sources(), CONTEXT);
  expect(input.projectName).toBe("p");
  expect(input.version).toBe("0.12.3");
  expect(input.location).toMatchObject({ latitude: 39.74, weatherFile: "weather.epw", weatherPlace: "Golden, CO, USA" });
  expect(input.site).toEqual({ maxVolumeFiles: ["volume.obj"], drawnSites: null, contextFiles: [], testSurfaceFiles: ["surfaces.obj"] });
  expect(input.criteria).toHaveLength(1);
  expect(input.criteria[0]).toMatchObject({ on: true, mode: "Sun hours", settingsLine: "21 Dec, 7 to 19 h", ruleLine: "Carve 70 %", outOfDate: false });
  expect(input.hasRunReport).toBe(true);
});

test("the summary or the studies failing leave their parts empty; the report is still gathered", async () => {
  const input = await gatherReportInput(sources({ summary: async () => { throw new Error("x"); }, studies: async () => { throw new Error("x"); },
                                                  version: async () => { throw new Error("x"); } }), CONTEXT);
  expect(input.summary).toBeNull();
  expect(input.studies).toEqual([]);
  expect(input.version).toBe("");
});
