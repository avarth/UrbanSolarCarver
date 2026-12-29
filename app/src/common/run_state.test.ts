// @vitest-environment node
import { expect, test } from "vitest";
import {
  criterionProgressOf, initialRunState, progressKey, runningCriterion, runProgressShare, runReducer, runStages, stageDisplayName, stageRunState, stagesDone,
} from "./run_state";

test("a stage of several criteria is done once each criterion's is; a criterion's own stage is read on its own", () => {
  let s = initialRunState([progressKey("1", "preprocessing"), progressKey("1", "thresholding"), progressKey("2", "thresholding"), progressKey(null, "exporting")]);
  expect(s.order).toEqual(["1:preprocessing", "1:thresholding", "2:thresholding", "exporting"]);
  expect(runStages(s)).toEqual(["preprocessing", "thresholding", "exporting"]);
  s = runReducer(s, { type: "stage_progress", stage: "thresholding", criterion: "1", done: 0, total: 1 });
  expect(stageRunState(s, "preprocessing")).toBe("done");
  expect(stageRunState(s, "thresholding")).toBe("running");
  expect(stageRunState(s, "thresholding", "2")).toBe("waiting");
  expect(stageRunState(s, "preprocessing", "2")).toBeNull();       // not in this run for criterion 2
  expect(stageRunState(s, "massing")).toBeNull();
  expect(stagesDone(s)).toEqual(["preprocessing"]);
  expect(criterionProgressOf(s)).toEqual({ 1: { preprocessing: "done", thresholding: "running" }, 2: { thresholding: "waiting" } });
  s = runReducer(s, { type: "stage_progress", stage: "exporting", criterion: null, done: 0, total: 1 });
  expect(stagesDone(s)).toEqual(["preprocessing", "thresholding"]);
});

test("the events of a run whose reply named no criterion stages go to the stage alone", () => {
  let s = initialRunState(["preprocessing", "thresholding"]);
  s = runReducer(s, { type: "stage_progress", stage: "preprocessing", criterion: "1", done: 2, total: 5 });
  expect(s.stages.preprocessing).toEqual({ state: "running", done: 2, total: 5 });
  expect(runningCriterion(s)).toBeNull();
});

test("run events build per-stage progress, issues and the final state", () => {
  let s = initialRunState(["preprocessing", "thresholding"]);
  s = runReducer(s, { type: "stage_progress", stage: "preprocessing", criterion: null, done: 3, total: 10 });
  s = runReducer(s, { type: "issue", stage: "preprocessing", criterion: null, code: "W1", message: "m" });
  s = runReducer(s, { type: "run_failed", error_type: "InputError", message: "broken", field_errors: [] });
  expect(s.stages.preprocessing).toMatchObject({ done: 3, total: 10 });
  expect(s.issues).toHaveLength(1);
  expect(s.final).toBe("failed");
  expect(s.failure).toMatchObject({ error_type: "InputError", message: "broken" });
});

test("a stage runs from its first progress and is done when a later stage starts or the run finishes", () => {
  let s = initialRunState(["preprocessing", "thresholding"], 1000);
  expect(s.stages.preprocessing.state).toBe("running");
  expect(s.stages.thresholding.state).toBe("waiting");
  s = runReducer(s, { type: "stage_progress", stage: "thresholding", criterion: null, done: 0, total: 1 });
  expect(s.stages.preprocessing.state).toBe("done");
  expect(s.stages.thresholding.state).toBe("running");
  expect(s.final).toBeNull();
  s = runReducer(s, { type: "run_finished", stages: ["preprocessing", "thresholding"], files: [] }, 7400);
  expect(s.stages.thresholding.state).toBe("done");
  expect(s.final).toBe("finished");
  expect(s.endedAt! - s.startedAt).toBe(6400);
});

test("a cancelled run leaves the unfinished stages as they were; a lost connection ends the run as lost", () => {
  let s = initialRunState(["preprocessing", "thresholding"]);
  s = runReducer(s, { type: "run_cancelled" });
  expect(s.final).toBe("cancelled");
  expect(s.stages.preprocessing.state).toBe("running");
  const lost = runReducer(initialRunState(["thresholding"]), { type: "connection_lost", code: 1006, reason: "" });
  expect(lost.final).toBe("connection_lost");
  expect(lost.lostConnectionCode).toBe(1006);
});

test("events after the last one change nothing", () => {
  const finished = runReducer(initialRunState(["thresholding"]), { type: "run_finished", stages: ["thresholding"], files: [] });
  expect(runReducer(finished, { type: "connection_lost", code: 1006, reason: "" })).toBe(finished);
});

test("the progress bar counts finished stages and the batch fraction of the running one", () => {
  let s = initialRunState(["preprocessing", "thresholding"]);
  expect(runProgressShare(s)).toBe(0);
  s = runReducer(s, { type: "stage_progress", stage: "preprocessing", criterion: null, done: 5, total: 10 });
  expect(runProgressShare(s)).toBeCloseTo(0.25);
  s = runReducer(s, { type: "stage_progress", stage: "thresholding", criterion: null, done: 0, total: 1 });
  expect(runProgressShare(s)).toBeCloseTo(0.5);
});

test("stages are named in plain words", () => {
  expect(["preprocessing", "thresholding", "exporting", "massing", "typical_building"].map(stageDisplayName))
    .toEqual(["Analysis", "Carving", "Envelope mesh", "Massing", "Typical building"]);
});

test("the typical building's calculation, which the run's reply does not list, goes in front of the stages and is no pipeline stage", () => {
  let s = initialRunState([progressKey("1", "preprocessing"), progressKey("1", "thresholding")]);
  s = runReducer(s, { type: "stage_progress", stage: "typical_building", criterion: null, done: 0, total: 1 });
  expect(s.order).toEqual(["typical_building", "1:preprocessing", "1:thresholding"]);
  expect(s.stages.typical_building.state).toBe("running");
  expect(s.stages["1:preprocessing"].state).toBe("waiting");
  expect(runningCriterion(s)).toBeNull();
  expect(runStages(s)).toEqual(["preprocessing", "thresholding"]);
  s = runReducer(s, { type: "stage_progress", stage: "typical_building", criterion: null, done: 1, total: 1 });
  s = runReducer(s, { type: "stage_progress", stage: "preprocessing", criterion: "1", done: 0, total: 1 });
  expect(s.order).toHaveLength(3);
  expect(s.stages.typical_building.state).toBe("done");
  expect(stagesDone(s)).toEqual([]);
  expect(runProgressShare(s)).toBeCloseTo(1 / 3);
});

test("an issue raised before any stage began (stage null, as the service sends it) is kept with the run's warnings", () => {
  let s = initialRunState(["preprocessing"]);
  s = runReducer(s, { type: "issue", stage: null, criterion: null, code: "UNUSED_SETTING", message: "epw_path is not used by this mode" });
  expect(s.issues).toEqual([{ stage: null, criterion: null, study: null, code: "UNUSED_SETTING", message: "epw_path is not used by this mode", values: {} }]);
  s = runReducer(s, { type: "issue", stage: "massing", criterion: null, code: "raised_part", message: "a part starts higher", values: { height_m: "3.00" } });
  expect(s.issues[1].values).toEqual({ height_m: "3.00" });
  expect(s.stages.preprocessing.state).toBe("running");
});
