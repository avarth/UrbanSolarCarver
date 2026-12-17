// The open project as a whole, against a fake service: what the 3D view and the steps draw and offer from the stages, the run
// summary and the stored settings, as the unit tests of each cannot show them together.
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as THREE from "three";
import type { ProjectDetail } from "../api_client/client";
import { FakeWebSocket } from "../api_client/fake_websocket_for_test";
import { FakeViewerScene } from "../viewer/fake_scene_for_test";
import {
  CARVED, CARVING, ENVELOPE, FakeService, NOTHING_RUN, buildPart, buttonIn, container, endWorkspaceTest, openStep, locationSection, openLocation,
  openWorkspace, pinnedBar, project, settle, startWorkspaceTest, switchMode, type,
} from "./project_workspace_for_test";

vi.mock("../viewer/scene", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/scene")>()), ViewerScene: (await import("../viewer/fake_scene_for_test")).FakeViewerScene,
}));

let service: FakeService;
beforeEach(startWorkspaceTest);
afterEach(endWorkspaceTest);

test("the sun path, the sky dome and the compass ring are sized to the maximum volume and the test surfaces together", async () => {
  service = new FakeService(NOTHING_RUN, null);
  // The maximum volume is the triangle from 0 to 1 m; the test surface lies apart from it, from 9 to 10 m along x
  service.inputFileContents["/inputs/test_surfaces/surfaces.obj"] = "v 9 0 0\nv 10 0 0\nv 9 1 0\nf 1 2 3\n";
  await openWorkspace(service, project(NOTHING_RUN));
  // The scene runs from 0 to 10 m along x and 0 to 1 m along y: centred at (5, 0.5) on the ground, 1.5 x 10 m wide
  expect(FakeViewerScene.latest!.sceneHemisphere).toEqual({ centre: [5, 0.5, 0], radius: 7.5 });
});

test("a project carved further with an earlier version keeps its note on the maximum volume", async () => {
  service = new FakeService(CARVED, CARVING);
  await openWorkspace(service, { ...project(CARVED), carving_chain: [{ mode: "daylight" }, { mode: "time-based" }] } as ProjectDetail);
  expect([...container().querySelectorAll(".inputs-step .input-box-hint")].map((hint) => hint.textContent)).toContain(
    "Carved by Daylight, then Sun hours. The earlier maximum volumes are kept in the project folder, in inputs/earlier_max_volumes.");
});

test("the 3D view draws no envelope while its stage is not recorded: a run that wrote it and then failed", async () => {
  service = new FakeService(CARVED, CARVING);
  await openWorkspace(service, project(CARVED));
  openStep("Result");
  await act(async () => buttonIn(buildPart("Envelope"), "Build envelope").click());
  await settle();
  const run = FakeWebSocket.opened[0];
  run.send({ type: "stage_progress", stage: "exporting", done: 0, total: 1 });
  await settle();
  service.summary = { carving: CARVING, envelope: { ...ENVELOPE, mesh_file: "export.obj" }, massing: null };      // written, not recorded
  run.send({ type: "run_failed", error_type: "RuntimeError", message: "exporting failed", field_errors: [] });
  await settle();
  expect(service.requests).toContain("GET /run/files/exporting/export.obj");
  expect(FakeViewerScene.latest!.layersWithObjects()).not.toContain("envelope");
});

test("the 3D view draws no building massing while its stage is not recorded: a run that wrote it and then failed", async () => {
  service = new FakeService(CARVED, CARVING);
  await openWorkspace(service, project(CARVED));
  await switchMode("develop");          // the massing is built in Develop
  await settle();
  await act(async () => buttonIn(container().querySelector(".develop-view")!, "Build massing").click());
  await settle();
  const run = FakeWebSocket.opened[0];
  run.send({ type: "stage_progress", stage: "massing", done: 0, total: 1 });
  await settle();
  service.massingOnDisk = true;         // written, not recorded
  run.send({ type: "run_failed", error_type: "RuntimeError", message: "massing failed", field_errors: [] });
  await settle();
  expect(service.requests).toContain("GET /run/files/massing/plates.obj");
  expect(FakeViewerScene.latest!.layersWithObjects()).not.toContain("building_massing");
});

test("a North not saved yet turns the drawn sun path with the compass ring, so the two agree until the new path comes", async () => {
  service = new FakeService(NOTHING_RUN, null);
  service.sunPath = { days: [{ date: "12-21", day_path: [[0, 1, 0], [0, 0, 1]], period_path: [], markers: [] }] };
  await openWorkspace(service, project(NOTHING_RUN));
  const towardFirstSun = () => {
    let dayPath: THREE.Line | null = null;
    FakeViewerScene.latest!.layers.get("sun_path")!.traverse((object) => { if (object instanceof THREE.Line) dayPath ??= object; });
    const first = new THREE.Vector3().fromBufferAttribute(dayPath!.geometry.getAttribute("position") as THREE.BufferAttribute, 0);
    return first.sub(new THREE.Vector3(...FakeViewerScene.latest!.sceneHemisphere!.centre)).normalize();
  };
  expect(towardFirstSun().y).toBeCloseTo(1);
  openLocation();
  type(locationSection().querySelector<HTMLInputElement>('[data-setting="north_deg"] input[type="number"]')!, "90");
  expect(service.savedValues).toEqual([]);
  expect(towardFirstSun().x).toBeCloseTo(1);
  expect(towardFirstSun().y).toBeCloseTo(0);
});

test("the Build envelope pinned in Criteria builds the envelope alone, and the 3D view draws it once its stage is done", async () => {
  service = new FakeService(CARVED, CARVING);
  await openWorkspace(service, project(CARVED));
  openStep("Criteria");
  await act(async () => buttonIn(pinnedBar(), "Build envelope").click());
  await settle();
  expect(service.runsStarted).toEqual([["exporting"]]);
  const run = FakeWebSocket.opened[0];
  run.send({ type: "stage_progress", stage: "exporting", done: 0, total: 1 });
  await settle();
  service.summary = { carving: CARVING, envelope: { ...ENVELOPE, mesh_file: "export.obj" }, massing: null };
  service.stages = { ...CARVED, exporting: "current" };
  run.send({ type: "run_finished", stages: ["exporting"], files: [] });
  await settle();
  expect(FakeViewerScene.latest!.layersWithObjects()).toContain("envelope");
  expect(buildPart("Envelope").querySelector(".envelope-results")).not.toBeNull();
});

test("a finished envelope stage draws the envelope file the run summary names and shows the volume of the same reply", async () => {
  service = new FakeService(CARVED, CARVING);
  await openWorkspace(service, project(CARVED));
  openStep("Result");
  await act(async () => buttonIn(buildPart("Envelope"), "Build envelope").click());
  await settle();
  const run = FakeWebSocket.opened[0];
  run.send({ type: "stage_progress", stage: "exporting", done: 0, total: 1 });
  await settle();
  expect(FakeViewerScene.latest!.layersWithObjects()).not.toContain("envelope");
  service.summary = { carving: CARVING, envelope: { mesh_file: "export.obj", envelope_volume_m3: 3900 }, massing: null };
  service.stages = { ...CARVED, exporting: "current" };
  run.send({ type: "run_finished", stages: ["exporting"], files: [] });
  await settle();
  expect(service.requests).toContain("GET /run/files/exporting/export.obj");
  expect(FakeViewerScene.latest!.layersWithObjects()).toContain("envelope");
  expect(buildPart("Envelope").querySelector(".number-tile-value")!.textContent).toBe("3 900 m³");
});


test("Build envelope, in Result and pinned in Criteria, is the primary button until the envelope is built, secondary while it is current, and primary again when out of date", async () => {
  for (const [exporting, expected] of [["missing", "primary-button"], ["current", "secondary-button"], ["out_of_date", "primary-button"]] as const) {
    service = new FakeService({ ...CARVED, exporting }, CARVING);
    if (exporting !== "missing") service.summary = { carving: CARVING, envelope: ENVELOPE, massing: null };
    await openWorkspace(service, project({ ...CARVED, exporting }));
    expect(buttonIn(pinnedBar(), "Build envelope").className).toBe(expected);       // the one pinned in Criteria, too
    openStep("Result");
    expect(buttonIn(buildPart("Envelope"), "Build envelope").className).toBe(expected);
    endWorkspaceTest();
    startWorkspaceTest();
  }
});
