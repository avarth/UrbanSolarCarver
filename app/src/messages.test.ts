// @vitest-environment node
import { expect, test } from "vitest";
import { dayAndMonth, inSentence, listedWithAnd, messages, plainText } from "./messages";

test("interface messages follow the copy rules", () => {
  const text = JSON.stringify(Object.values(messages).map(m => typeof m === "function" ? (m as (...values: number[]) => unknown)(1, 2, 3, 4) : m));
  expect(text).not.toMatch(/plates?\b|floor plate|—|NVIDIA/i);
  expect(text).toContain("No CUDA-enabled GPU found. USC runs on the CPU, which is slower.");
  expect(messages.fixSettingToRun("Voxel size")).toBe("Fix the voxel size to run the analysis");
});

test("the reasons a run button or a carving change waits, which fill the same slots, end alike: one sentence has no final period", () => {
  const oneSentence = [
    messages.runInProgress, messages.addMaxVolumeToRun, messages.addTestSurfacesToRun, messages.addMaxVolumeAndTestSurfacesToRun, messages.addSiteAndTestSurfacesToRun,
    messages.addTestSurfacesOfCriterionToRun("Daylight"), messages.turnOnCriterionToRun, messages.fixSettingsToRun,
    messages.fixSettingsInStepToRun("Criteria"), messages.fixSettingToRun("Voxel size"), messages.fixSettingInStepToRun("Voxel size", "Settings"),
    messages.weatherFileNeeded, messages.weatherFileNeededFor("Daylight"), messages.runButtonWaitsForGpu, messages.carvingWaitsForAnalysisOf("Daylight"),
    messages.addTestSurfacesFirst("Daylight"), messages.fixSettingOfCriterionToRun("Voxel size", "Daylight"),
    messages.fixSettingsOfCriterionToRun("Daylight"), messages.buildWaitsForFirstAnalysis, messages.buildWaitsForCarving,
  ];
  for (const reason of oneSentence) expect(reason).toMatch(/^[^.]+[^.]$/);
});

test("the engine stopped and access lost messages show the command as code, without markdown backticks", () => {
  for (const parts of [messages.engineStopped, messages.accessLost]) {
    expect(plainText(parts)).not.toContain("`");
    expect(parts).toContainEqual({ code: "usc ui" });
  }
  expect(plainText(messages.engineStopped)).toBe("The USC engine stopped. Start it again with usc ui, then reload this page.");
});

test("the grid over budget message groups digits and gives the voxel size to use", () => {
  expect(messages.gridOverBudget(884, 690807104, 500000000, 0.07)).toEqual({
    description: "This grid would have 884 voxels per side, 690\u202f807\u202f104 in total. The analysis can handle up to 500\u202f000\u202f000.",
    advice: "Use 0.07\u00a0m or more.",
  });
});

test("the GPU line of UX 5.1 names the device", () => {
  expect(messages.gpuReadyWithDevice("RTX 4070")).toBe("GPU ready: RTX 4070");
});

test("the count of settings to fix agrees with the number", () => {
  expect(messages.settingsToFix(1)).toBe("1 setting to fix");
  expect(messages.settingsToFix(3)).toBe("3 settings to fix");
});

test("dates and lists for the 3D view", () => {
  expect(dayAndMonth("12-21")).toBe("21 Dec");
  expect(listedWithAnd(["10", "12", "14"])).toBe("10, 12 and 14");
  expect(listedWithAnd(["21 Dec"])).toBe("21 Dec");
});

test("the notice of a new weather file names its location when the file has one", () => {
  expect(messages.weatherChangeColdPeriod("Brisbane, AUS", messages.periodDates(5, 3, 9, 20), messages.periodDates(9, 30, 5, 15)))
    .toBe("The cold period in the new weather file (Brisbane, AUS) is 3 May to 20 Sep. The analysis period is 30 Sep to 15 May.");
  expect(messages.weatherChangeColdPeriod(null, messages.periodDates(5, 3, 9, 20), messages.periodDates(9, 30, 5, 15)))
    .toBe("The cold period in the new weather file is 3 May to 20 Sep. The analysis period is 30 Sep to 15 May.");
  expect(messages.weatherChangeOtherHemisphere("Brisbane, AUS", "southern", "21 Jun, 10 to 14 h")).toBe(
    "The new weather file (Brisbane, AUS) is in the southern hemisphere, where winter is from June to August. " +
    "Shift the analysis period by six months, to 21 Jun, 10 to 14 h?");
  expect(messages.weatherChangeOtherHemisphere(null, "northern", "21 Dec, 10 to 14 h")).toBe(
    "The new weather file is in the northern hemisphere, where winter is from December to February. " +
    "Shift the analysis period by six months, to 21 Dec, 10 to 14 h?");
  expect(messages.periodDates(12, 21, 12, 22)).toBe("21 to 22 Dec");
});

test("a Still seen square below 100 % never reads 100 %", () => {
  expect(messages.viewStillSeenSquareLabel("Sea", 100)).toBe("Sea: 100\u00a0% of the view across the empty site remains");
  expect(messages.viewStillSeenSquareLabel("Sea", 99.6)).toBe("Sea: 99\u00a0% of the view across the empty site remains");
  expect(messages.viewStillSeenSquareLabel("Sea", 61.4)).toBe("Sea: 61 % of the view across the empty site remains");
});

test("a label inside a sentence keeps its acronyms", () => {
  expect(messages.fixSettingToRun("Floor area ratio (FAR)")).toBe("Fix the floor area ratio (FAR) to run the analysis");
  expect([inSentence("FAR"), inSentence("U of the walls"), inSentence("Ignore sun below")]).toEqual(["FAR", "U of the walls", "ignore sun below"]);
});
