// @vitest-environment node
import * as THREE from "three";
import { expect, test } from "vitest";
import type { WorkspaceMode } from "../common/WorkspaceModeSwitch";
import { messages } from "../messages";
import type { SkyDome } from "../api_client/client";
import type { StudyView } from "../viewer/study_values";
import { NO_VIEWER_RESULTS } from "../viewer_overlays/viewer_pane_types";
import { viewOfMode, type ViewSources } from "./view_of_mode";

const skyDomeOf = (weight: number) => ({ directions: [[0, 0, 1]], solid_angles: [0.1], weights: [weight] }) as SkyDome;
const DESIGN_DOME = skyDomeOf(1), STUDY_DOME = skyDomeOf(2);
const ENVELOPE = new THREE.BufferGeometry();
const STUDY = { values: [1] } as unknown as StudyView;

const SOURCES: ViewSources = {
  results: {
    results: { ...NO_VIEWER_RESULTS, skyDome: DESIGN_DOME, envelope: ENVELOPE }, dimmedLayers: ["envelope"], missingLayers: ["kept_voxels"],
    missingLayerNotes: { kept_voxels: "unreadable" }, runProgress: 0.5, overlayContent: "run report", testSurfacesCut: { groupId: "1", z: 4 },
  },
  step: "criteria", hasCriterion: true, emptyView: "add files", stampAction: "run it",
  studyView: { geometry: "envelope", view: STUDY, studyOutOfDate: false, skyDome: STUDY_DOME, skyDomeTitle: "Sky of the study", skyDomeMissing: false },
  simulateOverlay: "studies", inspectOverlay: "geometries", outputsOverlay: "project report",
};
const view = (mode: WorkspaceMode, changes: Partial<ViewSources> = {}) => viewOfMode(mode, { ...SOURCES, ...changes });
const study = (changes: Partial<ViewSources["studyView"]>) => view("simulate", { studyView: { ...SOURCES.studyView, ...changes } });

const MODES: WorkspaceMode[] = ["inputs", "design", "develop", "simulate", "inspect", "outputs"];
const inEachMode = <Value>(read: (mode: WorkspaceMode) => Value) => Object.fromEntries(MODES.map((mode) => [mode, read(mode)]));

test("each mode lays its own panel over the view", () => {
  expect(inEachMode((mode) => view(mode).overlayContent))
    .toEqual({ inputs: null, design: "run report", develop: null, simulate: "studies", inspect: "geometries", outputs: "project report" });
});

test("an empty project says so where files are added and in Envelope", () => {
  expect(inEachMode((mode) => view(mode).centreContent))
    .toEqual({ inputs: "add files", design: "add files", develop: null, simulate: null, inspect: null, outputs: null });
});

test("Inputs draws the maximum volume solid", () => {
  expect(inEachMode((mode) => view(mode, { studyView: { ...SOURCES.studyView, geometry: "none" } }).maxVolumeAppearance))
    .toEqual({ inputs: "solid", design: "ghost", develop: "ghost", simulate: "ghost", inspect: "ghost", outputs: "ghost" });
});

test("Envelope shows the layers of its step, the carving rule's cut and the stamp's button", () => {
  expect(view("design").shownByDefault).toContain("kept_voxels");
  expect(view("design", { step: "envelope_and_massing" }).shownByDefault).toContain("envelope");
  expect(inEachMode((mode) => view(mode).testSurfacesCut))
    .toEqual({ inputs: null, design: { groupId: "1", z: 4 }, develop: null, simulate: null, inspect: null, outputs: null });
  expect(view("design", { hasCriterion: false }).testSurfacesCut).toBeNull();
  expect(MODES.filter((mode) => view(mode).stampAction !== null)).toEqual(["design"]);
});

test("only Envelope remembers that the user hid the sky dome", () => {
  expect(MODES.filter((mode) => view(mode).skyDomeChoiceRemembered)).toEqual(["design"]);
});

test("Develop names the parts of the massing, and shows the envelope until there is one", () => {
  expect(MODES.filter((mode) => view(mode).massingLegend)).toEqual(["develop"]);
  expect(view("develop").shownByDefault).toContain("envelope");
  const built = { ...SOURCES.results, results: { ...SOURCES.results.results, massing: new THREE.BufferGeometry() } };
  expect(view("develop", { results: built }).shownByDefault).not.toContain("envelope");
});

test("Simulate draws the study and its sky dome over the results of the runs", () => {
  const shown = study({});
  expect(shown.study).toBe(STUDY);
  expect(shown.results).toEqual({ ...SOURCES.results.results, skyDome: STUDY_DOME });
  expect(shown.skyDomeTitle).toBe("Sky of the study");
  expect(MODES.filter((mode) => view(mode).results.skyDome === DESIGN_DOME)).toEqual(["inputs", "design", "develop", "inspect", "outputs"]);
});

test("a study on the envelope sees through it, and a study on a geometry has a solid maximum volume", () => {
  const drawn = (["none", "max_volume", "envelope"] as const).map((geometry) => study({ geometry }));
  expect(drawn.map((shown) => shown.envelopeSeeThrough)).toEqual([false, false, true]);
  expect(drawn.map((shown) => shown.maxVolumeAppearance)).toEqual(["ghost", "solid", "solid"]);
});

test("only the study is out of date in Simulate, and Inspect dims nothing", () => {
  expect(inEachMode((mode) => view(mode).dimmedLayers))
    .toEqual({ inputs: ["envelope"], design: ["envelope"], develop: ["envelope"], simulate: [], inspect: [], outputs: ["envelope"] });
  expect(study({ studyOutOfDate: true })).toMatchObject({ studyOutOfDate: true, dimmedLayers: ["sky_dome"], missingLayers: [] });
  expect(study({ skyDomeMissing: true }).missingLayers).toEqual(["sky_dome"]);
});

test("the stamp tells the user what to run in that mode", () => {
  const notes = messages.viewerStampOutOfDateNotes;
  expect(inEachMode((mode) => view(mode).outOfDateNote))
    .toEqual({ inputs: notes.design, design: notes.design, develop: notes.develop, simulate: notes.simulate, inspect: notes.design, outputs: notes.design });
});
