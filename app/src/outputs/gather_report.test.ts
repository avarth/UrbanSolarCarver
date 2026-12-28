import { expect, test, vi } from "vitest";
import type { StudiesReply } from "../api_client/client";
import { project } from "../workspace/project_workspace_for_test";
import type { StudyValues } from "../viewer/study_values_decoder";
import { VIEW_METHOD } from "../viewer/study_values_for_test";
import type { ReportPainter } from "./report_pictures";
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
  scorePoints: async () => { throw new Error("404"); },
  sky: async () => null,
  ...overrides,
});
const CONTEXT: ReportContext = {
  stages: BUILT, runInProgress: false, develop: null, drawnSites: null, massingFloors: null, surroundingsBlock: null, voxelSize: 1, keySettings: [], north: 0, written: new Date(2026, 11, 17),
  word: () => ({ settingsLine: "21 Dec, 7 to 19 h", changedSettings: [], ruleLine: "Performance to keep 70 %" }), scoreUnitOf: () => "h", painter: null,
};

test("each study with its card, one whose values fail without a card, one not run without fetching its values", async () => {
  const fetched: string[] = [];
  const input = await gatherReportInput(sources({ studyValues: async (id) => { fetched.push(id); if (id === "2") throw new Error("404"); return VALUES; } }), CONTEXT);
  expect(fetched).toEqual(["1", "2"]);
  expect(input.studies.map((each) => [each.name, each.measures, each.card === null])).toEqual(
    [["Sun on the square", "Sun hours", false], ["Old study", "Sun hours", true], ["Not run", "Sun hours", true]]);
  expect(input.studies[0].card!.rows.at(-1)!.lost).toBeCloseTo(0.25);
});

test("the project's location, weather file, site and criteria, worded as the cards word them", async () => {
  const input = await gatherReportInput(sources(), CONTEXT);
  expect(input.projectName).toBe("p");
  expect(input.version).toBe("0.12.3");
  expect(input.location).toMatchObject({ latitude: 39.74, weatherFile: "weather.epw", weatherPlace: "Golden, CO, USA" });
  expect(input.site).toEqual({ maxVolumeFiles: ["volume.obj"], drawnSites: null, contextFiles: [], terrainFiles: [], distantFeatures: [], drawnFeatures: [], testSurfaceFiles: ["surfaces.obj"] });
  expect(input.criteria).toHaveLength(1);
  expect(input.criteria[0]).toMatchObject({ on: true, mode: "Sun hours", settingsLine: "21 Dec, 7 to 19 h", ruleLine: "Performance to keep 70 %", outOfDate: false });
});

test("the summary or the studies failing leave their parts empty; the report is still gathered", async () => {
  const input = await gatherReportInput(sources({ summary: async () => { throw new Error("x"); }, studies: async () => { throw new Error("x"); },
                                                  version: async () => { throw new Error("x"); } }), CONTEXT);
  expect(input.summary).toBeNull();
  expect(input.studies).toEqual([]);
  expect(input.version).toBe("");
});

test("a view criterion's line names what it keeps in view: its target sets by their shown names, or its distant features", async () => {
  const picked: string[][] = [];
  const withView = async () => {
    const detail = project(BUILT);
    return { ...detail, inputs: { ...detail.inputs, test_surfaces: [...detail.inputs.test_surfaces, { name: "set_1.ply", triangle_count: 2, shown_name: "Square" }] },
             criteria: [{ ...detail.criteria![0], settings: { mode: "view" }, view_look_at: "targets" as const, view_target_files: ["set_1.ply"] },
                        { ...detail.criteria![0], id: "2", settings: { mode: "view" }, view_look_at: "features" as const, view_feature_ids: [4, 9] }] };
  };
  await gatherReportInput(sources({ project: withView }), { ...CONTEXT, viewFeatureNames: new Map([[4, "Sea"], [9, "Hills"]]),
    word: (_entry, names) => { picked.push([...names]); return { settingsLine: null, changedSettings: [], ruleLine: "" }; } });
  expect(picked).toEqual([["Square"], ["Sea", "Hills"]]);
});

test("a study's figures in each case simulated, from the empty site on; a target of 0 is no target", async () => {
  const [entry] = STUDIES.studies;
  const studies = { ...STUDIES, studies: [{ ...entry, entry: { ...entry.entry, target: 0 } }] } as StudiesReply;
  const { studies: [gathered] } = await gatherReportInput(sources({ studies: async () => studies }), CONTEXT);
  expect(gathered.target).toBeNull();
  expect(gathered.range[1]).toBeCloseTo(4, 1);
  expect(gathered.cases.map(({ stand, statistics }) => [stand, statistics.mean, statistics.keptShare])).toEqual([["none", 4, 1], ["max_volume", 3, 0.75]]);
  expect(gathered.measuredOn).toEqual(["surfaces.obj"]);
});

test.each([[true, "Terrain around the site"], [false, "Flat ground"]])("the report says whether the ground a study measured is the terrain (%s)", async (onTerrain, measured) => {
  const [entry] = STUDIES.studies;
  const studies = { ...STUDIES, studies: [{ ...entry, entry: { ...entry.entry, settings: { surfaces_from: ["ground"] } } }] } as StudiesReply;
  const values = { ...VALUES, header: { ...VALUES.header, ground_on_terrain: onTerrain } };
  const { studies: [gathered] } = await gatherReportInput(sources({ studies: async () => studies, studyValues: async () => values }), CONTEXT);
  expect(gathered.measuredOn[0]).toBe(measured);
});

test("the pictures of what is built; one that fails is left out, and the report goes on", async () => {
  const problem = vi.spyOn(console, "error").mockImplementation(() => {});
  const painter: ReportPainter = { site: () => { throw new Error("lost"); }, testSurfaceSets: () => [], envelope: () => "data:envelope", carvedByCriterion: () => null, kept: () => null,
                                   massing: () => "data:massing", study: (_values, stand) => `data:${stand}`, overview: () => null, dispose: () => {} };
  const input = await gatherReportInput(sources(), { ...CONTEXT, painter });
  expect(input.pictures).toEqual({ site: null, testSurfaceSets: [], envelope: "data:envelope", carvedByCriterion: null, massing: null });     // the massing is not built
  expect(input.studies.map(({ picture }) => picture)).toEqual(["data:max_volume", null, null]);
  expect(problem).toHaveBeenCalledOnce();
  problem.mockRestore();
});

/** Four unit patches: two facing up, one facing south and one facing north. */
const VIEW_QUADS = Float32Array.from([0, 1, 2, 3].flatMap((point) => (point < 2 ? [0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0] : point === 2 ? [0, 0, 0, 1, 0, 0, 1, 0, 1, 0, 0, 1] : [1, 0, 0, 0, 0, 0, 0, 0, 1, 1, 0, 1])));
const STEEP = Uint8Array.from([0, 0, 1, 1]);
const feature = (name: string, open: number) => ({ name, surface: { suitable: { open }, all: { open } }, standing: { suitable: { open }, all: { open } } });
const viewStudies = (from: string, settings: object, state = "current") => ({ studies: [{ entry: { id: "1", name: "Views", colour: "#123456", metric: "view_features", view_from: from, settings, test_surface_files: [] }, state, geometries: [] }],
                                                           metrics: [{ name: "view_features", label: "Distant features in view", unit: "%", group: "view" }] }) as unknown as StudiesReply;

test("a view study has the card of views, and no mean counts the points it leaves out", async () => {
  const values: StudyValues = {
    header: { frame: [0, 0, 0], point_count: 4, columns: ["open", "max_volume"], unit: "%", geometry: "max_volume", geometry_point_count: 0, view_from: "surfaces", method: VIEW_METHOD,
              features: [feature("Old name", 80), feature("Hill", 10)] },
    quads: VIEW_QUADS, values: { open: Float32Array.from([80, 0, 40, 0]), max_volume: Float32Array.from([40, 0, 10, 0]) }, leftOut: Uint8Array.from([0, 1, 0, 2]),
    standing: { open: Float32Array.from([90, 0, 70, 60]), max_volume: Float32Array.from([50, 0, 30, 20]) }, steep: STEEP,
  };
  const read = (state: string, settings: object = {}) => gatherReportInput(sources({ studies: async () => viewStudies("surfaces", { view_feature_ids: [4, 9], viewpoint: "surface", ...settings }, state), studyValues: async () => values }),
                                                    { ...CONTEXT, viewFeatureNames: new Map([[4, "Sea"], [9, "Hill"]]) });
  const { studies: [gathered] } = await read("current");
  expect(gathered.card).toBeNull();
  expect(gathered.view!.rows.map((row) => row.mean)).toEqual([40, 10]);
  expect(gathered.area).toBe(1);
  expect(gathered.areaUnderBuilding).toBe(1);       // the ground inside a neighbor, not the surface that faces away nor the one that does not suit
  expect(gathered.surfacesByOrientation.map(({ orientation, statistics }) => [orientation, statistics.mean])).toEqual([["S", 10]]);
  expect(gathered.areaUnsuitable).toBe(1);
  const [standing] = (await read("current", { viewpoint: "standing" })).studies;
  expect([standing.view!.viewpoint, standing.view!.rows.map((row) => row.mean), standing.area, standing.areaUnderBuilding]).toEqual(["standing", [90, 50], 1, 1]);
  const [included] = (await read("current", { viewpoint: "standing", include_unsuitable: true })).studies;
  expect([included.view!.included, included.area]).toEqual([true, 3]);
  expect((await read("current", { viewpoint: undefined })).studies[0].view).toBeNull();
  expect(gathered.view!.features.map(({ name }) => name)).toEqual(["Sea", "Hill"]);
  expect((await read("out_of_date")).studies[0].view!.features[0].name).toBe("Old name");
});

test("a study of the building leaves the faces without a figure out of its orientations", async () => {
  const values: StudyValues = {
    header: { frame: [0, 0, 0], point_count: 4, columns: ["envelope"], unit: "%", geometry: "envelope", geometry_point_count: 4, view_from: "building", method: VIEW_METHOD },
    quads: VIEW_QUADS, values: { envelope: Float32Array.from([80, 60, 40, 0]) }, leftOut: Uint8Array.from([0, 0, 0, 2]),
    standing: { envelope: Float32Array.from([95, 85, 75, 65]) }, steep: STEEP,
  };
  const { studies: [gathered] } = await gatherReportInput(sources({ studies: async () => viewStudies("building", { geometry: "envelope", sample_geometry: true, viewpoint: "surface", include_unsuitable: true }), studyValues: async () => values }), CONTEXT);
  expect(gathered.buildingByOrientation.map(({ orientation, statistics }) => [orientation, statistics.mean])).toEqual([["up", 70], ["S", 40]]);
  expect(gathered.areaUnderBuilding).toBe(0);
});
