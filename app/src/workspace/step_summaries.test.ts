import { expect, test } from "vitest";
import { projectSettingsSummary, settingsToFixIn, stepMark, stepNotUsableYet, stepSummary, type ProjectViewState } from "./step_summaries";
import { STEP_NAMES, type PipelineStage, type SettingPlace, type StageState } from "../stages";
import { distinctNames } from "./workspace_view_state";

const NBSP = "\u00a0";

interface StateOverrides {
  maxVolume?: number;
  weather?: boolean;
  context?: number;
  blocks?: number;
  terrain?: number;
  mode?: string;
  north?: number;
  voxelSize?: number;
  settingsToFix?: Partial<Record<SettingPlace, number>>;
  keptPercent?: number;
  totalFloorArea?: number;
  storeys?: number;
  stages?: Partial<Record<PipelineStage, StageState>>;
}

function stateWith(overrides: StateOverrides): ProjectViewState {
  return {
    maxVolumeFiles: overrides.maxVolume ?? 1,
    hasWeatherFile: overrides.weather ?? false,
    contextFiles: overrides.context ?? 0,
    drawnBlocks: overrides.blocks ?? 0,
    terrainFiles: overrides.terrain ?? 0,
    mode: overrides.mode ?? "time-based",
    northDegrees: overrides.north ?? 0,
    voxelSize: overrides.voxelSize ?? 1,
    settingsToFix: overrides.settingsToFix ?? {},
    keptPercent: overrides.keptPercent ?? null,
    totalFloorArea: overrides.totalFloorArea ?? null,
    storeys: overrides.storeys ?? null,
    stages: { preprocessing: "missing", thresholding: "missing", exporting: "missing", massing: "missing", ...overrides.stages },
  };
}

test("the steps are inputs (titled Site), Criteria, Envelope and massing and Export", () => {
  expect(STEP_NAMES).toEqual(["inputs", "criteria", "envelope_and_massing", "export"]);
});

test("closed steps summarise their state in the UX spec's words", () => {
  expect(stepSummary("inputs", stateWith({ maxVolume: 1, weather: true }))).toBe("1 volume");     // the weather file is in Settings
  expect(stepSummary("envelope_and_massing", stateWith({ totalFloorArea: 4820, storeys: 7, stages: { exporting: "current", massing: "current" } })))
    .toBe("Envelope built");
  expect(stepSummary("envelope_and_massing", stateWith({ stages: { exporting: "out_of_date", massing: "out_of_date" } }))).toBe("Out of date");
});

test("the inputs summary counts the site's files per role and names a missing maximum volume", () => {
  expect(stepSummary("inputs", stateWith({ maxVolume: 2 }))).toBe("2 volumes");
  expect(stepSummary("inputs", stateWith({ maxVolume: 0 }))).toBe("Maximum volume missing");
  expect(stepSummary("inputs", stateWith({ maxVolume: 0, weather: true }))).toBe("Maximum volume missing");
});

const THESSALONIKI = { latitude: 40.5965, longitude: 22.9519, time_zone: 2, time_zone_origin: "typed" as const };

test("the Settings summary begins with a typed location, two decimals, S and W for negatives", () => {
  const typed = { location: { ...THESSALONIKI, source: "typed" as const }, place: null };
  expect(projectSettingsSummary(stateWith({}), typed)).toBe(`40.60° N, 22.95° E. North 0°, 1${NBSP}m voxels`);
  const southWest = { location: { ...THESSALONIKI, latitude: -27.3812, longitude: -153.0251, source: "typed" as const }, place: null };
  expect(projectSettingsSummary(stateWith({}), southWest)).toBe(`27.38° S, 153.03° W. North 0°, 1${NBSP}m voxels`);
});

test("the Settings summary names a location from the weather file by its place, and a missing one", () => {
  const fromFile = { location: { ...THESSALONIKI, source: "weather_file" as const }, place: "Thessaloniki, GRC" };
  expect(projectSettingsSummary(stateWith({ north: 10, voxelSize: 0.5 }), fromFile)).toBe(`Thessaloniki, GRC (weather file). North 10°, 0.5${NBSP}m voxels`);
  const fileWithoutPlace = { location: { ...THESSALONIKI, source: "weather_file" as const }, place: null };
  expect(projectSettingsSummary(stateWith({}), fileWithoutPlace)).toBe(`40.60° N, 22.95° E (weather file). North 0°, 1${NBSP}m voxels`);
  expect(projectSettingsSummary(stateWith({}))).toBe(`Location not set. North 0°, 1${NBSP}m voxels`);
  expect(projectSettingsSummary(stateWith({ north: 12.5, voxelSize: 2 }), { location: null, place: null })).toBe(`Location not set. North 12.5°, 2${NBSP}m voxels`);
});

test("the project settings in a line: their settings to fix are counted apart from the steps", () => {
  const state = stateWith({ settingsToFix: { project_settings: 1 } });
  expect(settingsToFixIn("project_settings", state)).toBe(1);
  for (const step of STEP_NAMES) expect(stepMark(step, state), step).not.toBe("error");
});

test("the criteria summary of one criterion joins its mode and its carving", () => {
  expect(stepSummary("criteria", stateWith({ mode: "benefit", keptPercent: 56.2, stages: { thresholding: "current" } }))).toBe(`Solar heating, 56${NBSP}% kept`);
  expect(stepSummary("criteria", stateWith({ mode: "daylight", keptPercent: 56.2, stages: { thresholding: "out_of_date" } }))).toBe("Daylight, Out of date");
  expect(stepSummary("criteria", stateWith({ mode: "radiative_cooling" }))).toBe("Night cooling, Not run yet");
  expect(stepSummary("criteria", stateWith({ stages: { thresholding: "out_of_date" } }))).toBe("Sun hours, Out of date");     // no run summary read
  expect(stepSummary("criteria", stateWith({ settingsToFix: { criteria: 2 } }))).toBe("2 settings to fix");
});

test("the criteria summary says Off for the only criterion when it is off, and All off when every one of several is", () => {
  expect(stepSummary("criteria", { ...stateWith({ mode: "daylight", stages: { thresholding: "current" }, keptPercent: 56.2 }), criterionOff: true })).toBe("Daylight, Off");
  expect(stepSummary("criteria", { ...stateWith({ stages: { thresholding: "current" } }), criteriaInChain: [] })).toBe("All off");
});

test("the criteria summary of several criteria reads as the sequence of the active ones, with the share each kept", () => {
  const chain: { name: string; keptPercent: number | null }[] = [{ name: "Daylight on windows", keptPercent: 70.2 }, { name: "Solar heating", keptPercent: 80 }];
  const withChain = (stages: Partial<Record<PipelineStage, StageState>>, criteriaInChain = chain) => ({ ...stateWith({ stages }), criteriaInChain });
  expect(stepSummary("criteria", withChain({ thresholding: "current" }))).toBe(`Daylight on windows 70${NBSP}%, then Solar heating 80${NBSP}%`);
  expect(stepSummary("criteria", withChain({ thresholding: "current" }, [chain[0], { name: "Night cooling", keptPercent: null }])))
    .toBe(`Daylight on windows 70${NBSP}%, then Night cooling`);
  expect(stepSummary("criteria", withChain({ thresholding: "out_of_date" }))).toBe("Out of date");
  expect(stepSummary("criteria", withChain({}))).toBe("Not run yet");
});

test("the envelope and export summaries follow the envelope's stage: the massing is built and downloaded in Develop", () => {
  expect(stepSummary("envelope_and_massing", stateWith({}))).toBe("Not built yet");
  expect(stepSummary("export", stateWith({ stages: { exporting: "current", massing: "missing" } }))).toBe("Envelope ready");
  expect(stepSummary("export", stateWith({ stages: { exporting: "current", massing: "out_of_date" } }))).toBe("Envelope ready");
  expect(stepSummary("export", stateWith({ stages: { exporting: "out_of_date", massing: "current" } }))).toBe("Out of date");
  expect(stepSummary("export", stateWith({ stages: { massing: "current" } }))).toBe("Not built yet");
});

test("the envelope summary says whether the envelope is built, whatever the massing (built in Develop)", () => {
  const summaryOf = (exporting: StageState, massing: StageState) =>
    stepSummary("envelope_and_massing", stateWith({ totalFloorArea: 4820, storeys: 7, stages: { exporting, massing } }));
  expect(summaryOf("current", "missing")).toBe("Envelope built");
  expect(summaryOf("current", "out_of_date")).toBe("Envelope built");
  expect(summaryOf("missing", "current")).toBe("Not built yet");
  expect(summaryOf("out_of_date", "current")).toBe("Out of date");
});

test("Export can be used once a part is built: its mesh format applies to the massing too", () => {
  expect(stepNotUsableYet("export", stateWith({}))).toBe("Build the envelope to export it");
  expect(stepNotUsableYet("export", stateWith({ stages: { massing: "current" } }))).toBeNull();
  expect(stepNotUsableYet("export", stateWith({ stages: { exporting: "current" } }))).toBeNull();
});

test("Criteria can always be used, as it holds the mode and Run analysis; Envelope waits for an analysis", () => {
  expect(stepNotUsableYet("criteria", stateWith({}))).toBeNull();
  expect(stepNotUsableYet("envelope_and_massing", stateWith({}))).toBe("Run the analysis in Criteria before building the envelope");
  expect(stepNotUsableYet("envelope_and_massing", stateWith({ stages: { thresholding: "out_of_date" } }))).toBeNull();
});

test("each step's mark: done, a setting to fix, or nothing yet", () => {
  expect(stepMark("inputs", stateWith({}))).toBe("done");
  expect(stepMark("inputs", stateWith({ maxVolume: 0 }))).toBe("none");
  expect(stepMark("criteria", stateWith({ stages: { preprocessing: "current", thresholding: "current" } }))).toBe("done");
  expect(stepMark("criteria", stateWith({ stages: { thresholding: "out_of_date" } }))).toBe("none");
  expect(stepMark("envelope_and_massing", stateWith({ stages: { exporting: "current", massing: "missing" } }))).toBe("done");
  expect(stepMark("export", stateWith({ stages: { exporting: "current", massing: "out_of_date" } }))).toBe("done");
  expect(stepMark("envelope_and_massing", stateWith({ stages: { exporting: "out_of_date", massing: "current" } }))).toBe("none");
});

test("a setting to fix is counted and marked on the step that holds it", () => {
  const state = stateWith({ settingsToFix: { criteria: 1, envelope_and_massing: 2 },
                            stages: { preprocessing: "current", thresholding: "current", exporting: "current", massing: "current" } });
  expect(stepSummary("criteria", state)).toBe("1 setting to fix");
  expect(stepMark("criteria", state)).toBe("error");
  expect(stepSummary("envelope_and_massing", state)).toBe("2 settings to fix");
  expect(stepMark("envelope_and_massing", state)).toBe("error");
  expect(stepMark("export", stateWith({ settingsToFix: { export: 1 } }))).toBe("error");
  expect(stepSummary("export", stateWith({ settingsToFix: { export: 1 } }))).toBe("1 setting to fix");
});

test("the inputs summary counts the context files and names the terrain when there are some", () => {
  expect(stepSummary("inputs", stateWith({ maxVolume: 1, context: 3 }))).toBe("1 volume, 3 context files");
  expect(stepSummary("inputs", stateWith({ maxVolume: 1, context: 1, terrain: 1, weather: true }))).toBe("1 volume, 1 context file, terrain");
  expect(stepSummary("inputs", stateWith({ maxVolume: 1, terrain: 2 }))).toBe("1 volume, terrain");
});

test("the inputs summary counts the drawn blocks beside the context files, with sites or with files", () => {
  expect(stepSummary("inputs", stateWith({ maxVolume: 1, context: 2, blocks: 3 }))).toBe("1 volume, 2 context files, 3 drawn blocks");
  expect(stepSummary("inputs", stateWith({ maxVolume: 1, blocks: 1, terrain: 1 }))).toBe("1 volume, 1 drawn block, terrain");
  const withSites = { ...stateWith({ blocks: 2, context: 1 }), sites: { count: 1, area: 800 } };
  expect(stepSummary("inputs", withSites)).toBe("1 site, 800 m², 1 context file, 2 drawn blocks");
  expect(stepSummary("inputs", { ...withSites, contextFiles: 0, drawnBlocks: 2 })).toBe("1 site, 800 m², 2 drawn blocks");
});

test("criteria the user did not name read by their mode in the summary, by their whole name when two share a mode, numbered when that is shared too", () => {
  const unnamed = (name: string, mode: string) => ({ name, named_by_user: false, settings: { mode } });
  expect(distinctNames([unnamed("Daylight on windows", "daylight"), unnamed("Sun hours on facades", "time-based")]))
    .toEqual(["Daylight", "Sun hours"]);
  expect(distinctNames([unnamed("Sun hours on facades", "time-based"), unnamed("Sun hours on roofs", "time-based"),
                        { name: "Winter sun", named_by_user: true, settings: { mode: "time-based" } }]))
    .toEqual(["Sun hours on facades", "Sun hours on roofs", "Winter sun"]);
  expect(distinctNames([unnamed("Sun hours on facades", "time-based"), unnamed("Sun hours on facades", "time-based")]))
    .toEqual(["Sun hours on facades (1)", "Sun hours on facades (2)"]);
});
