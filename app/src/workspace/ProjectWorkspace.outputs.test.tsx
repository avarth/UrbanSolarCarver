// Outputs (design/workspace-modes.md, stage 1): the workspace that holds every file to take away and the mesh format. Carve has no
// Export step and Develop no download list; Files in Outputs, a format setting to fix and a format run's warnings lead there.
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { FakeWebSocket } from "../api_client/fake_websocket_for_test";
import { FakeViewerScene } from "../viewer/fake_scene_for_test";
import type { PipelineStage, StageState } from "../stages";
import {
  CARVING, ENVELOPE, FakeService, MASSING, buttonIn, closeProjectSettings, container, endWorkspaceTest, openProjectSettings, openWorkspace, project,
  reasonOf, settle, startWorkspaceTest, switchMode, type, voxelSizeField, waitForTheSave,
} from "./project_workspace_for_test";

vi.mock("../viewer/scene", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/scene")>()), ViewerScene: (await import("../viewer/fake_scene_for_test")).FakeViewerScene,
}));

let service: FakeService;
beforeEach(startWorkspaceTest);
afterEach(endWorkspaceTest);

const BOTH_BUILT: Record<PipelineStage, StageState> = { preprocessing: "current", thresholding: "current", exporting: "current", massing: "current" };
/** The titles of Carve's step rows. */
const stepTitles = () => [...container().querySelectorAll(".workspace-panel:not([hidden]) .step-title")].map((title) => title.textContent);
/** The files Outputs offers, by their button's text. */
const downloadLabels = () => [...container().querySelectorAll(".outputs-panel .download-list li button")].map((button) => button.textContent);
const outputsPanel = () => container().querySelector<HTMLElement>(".outputs-panel");

test("Carve has no Export step and Develop no downloads; Outputs lists the envelope's and the massing's files with the settings and the project", async () => {
  service = new FakeService(BOTH_BUILT, CARVING);
  service.summary = { carving: CARVING, envelope: ENVELOPE, massing: MASSING };
  await openWorkspace(service, project(BOTH_BUILT, { final_mesh_format: "ply" }));
  expect(stepTitles()).toEqual(["Site", "Criteria", "Envelope"]);
  expect(outputsPanel()).toBeNull();
  switchMode("develop");
  expect(container().querySelector(".develop-panel .download-list")).toBeNull();
  switchMode("outputs");
  expect(outputsPanel()!.getAttribute("aria-label")).toBe("Outputs");
  expect(downloadLabels()).toEqual(["Carved envelope (PLY)", "Massing (PLY)", "Massing data (JSON)", "Settings (config.yaml)", "Whole project (zip)"]);
  expect(outputsPanel()!.querySelector('[data-setting="final_mesh_format"]')).not.toBeNull();
});

test("with neither part built Outputs says why and still offers the mesh format; with one part built it lists that part's files", async () => {
  const carvedOnly: Record<PipelineStage, StageState> = { ...BOTH_BUILT, exporting: "missing", massing: "missing" };
  service = new FakeService(carvedOnly, CARVING);
  await openWorkspace(service, project(carvedOnly, { final_mesh_format: "ply" }));
  switchMode("outputs");
  expect(outputsPanel()!.textContent).toContain("Build the envelope to export it");
  expect(outputsPanel()!.querySelector('[data-setting="final_mesh_format"] input')).not.toBeNull();
  expect(downloadLabels()).toEqual(["Settings (config.yaml)", "Whole project (zip)"]);
  endWorkspaceTest();
  startWorkspaceTest();

  const massingOnly: Record<PipelineStage, StageState> = { ...BOTH_BUILT, exporting: "missing" };
  service = new FakeService(massingOnly, CARVING);
  service.summary = { carving: CARVING, envelope: null, massing: MASSING };
  await openWorkspace(service, project(massingOnly, { final_mesh_format: "ply" }));
  switchMode("outputs");
  expect(outputsPanel()!.textContent).not.toContain("Build the envelope to export it");
  expect(downloadLabels()).toEqual(["Massing (PLY)", "Massing data (JSON)", "Settings (config.yaml)", "Whole project (zip)"]);
});

test("Outputs draws the envelope with the context, terrain and base image, and no Carve panel", async () => {
  service = new FakeService(BOTH_BUILT, CARVING);
  service.summary = { carving: CARVING, envelope: { ...ENVELOPE, mesh_file: "export.obj" }, massing: MASSING };      // the fake serves an OBJ envelope
  await openWorkspace(service, project(BOTH_BUILT, { final_mesh_format: "obj" }));
  // Drawn here: the maximum volume, the test surfaces and the envelope (no context, terrain or base image in this project)
  expect(FakeViewerScene.latest!.layersWithObjects()).toEqual(expect.arrayContaining(["max_volume", "test_surfaces", "envelope"]));
  switchMode("outputs");
  expect([...FakeViewerScene.latest!.visibleLayers]).toEqual(["envelope"]);
  expect(container().querySelector<HTMLElement>(".workspace-panel:not(.outputs-panel)")!.hidden).toBe(true);
});

const chooseMeshFormat = async (format: string) => {
  await act(async () => container().querySelector<HTMLInputElement>(`[data-setting="final_mesh_format"] input[value="${format}"]`)!.click());
  await waitForTheSave();
  await settle();
};
const downloadButton = (label: string) => buttonIn(container().querySelector(".download-list")!, label);

test("the 3D view and Outputs use the envelope file that was built, not a format stored since without a build", async () => {
  const built: Record<PipelineStage, StageState> = { preprocessing: "current", thresholding: "current", exporting: "out_of_date", massing: "missing" };
  service = new FakeService(built, CARVING);
  service.summary = { carving: CARVING, envelope: ENVELOPE, massing: null };          // export.ply on disk
  await openWorkspace(service, project(built, { final_mesh_format: "obj" }));                  // OBJ stored while Carving was locked
  const envelopeRequests = service.requests.filter((request) => request.includes("/run/files/exporting/"));
  expect(envelopeRequests).toEqual(["GET /run/files/exporting/export.ply"]);
  switchMode("outputs");
  const envelopeDownload = container().querySelector(".download-list li")!;
  expect(envelopeDownload.textContent).toBe("Carved envelope (PLY)Out of dateBuilt as PLY; the next envelope build writes OBJ.");
});

test("a format change rebuilds both parts that exist; while it runs their old files wait: the run removes them, so a download would find none", async () => {
  const built: Record<PipelineStage, StageState> = { preprocessing: "current", thresholding: "current", exporting: "current", massing: "current" };
  service = new FakeService(built, CARVING);
  service.summary = { carving: CARVING, envelope: ENVELOPE, massing: MASSING };
  await openWorkspace(service, project(built, { final_mesh_format: "ply" }));
  switchMode("outputs");
  expect(downloadButton("Carved envelope (PLY)").disabled).toBe(false);
  await chooseMeshFormat("obj");
  expect(service.runsStarted).toEqual([["exporting", "massing"]]);
  const run = FakeWebSocket.opened[0];
  run.send({ type: "stage_progress", stage: "exporting", done: 0, total: 1 });
  await settle();
  expect(downloadButton("Carved envelope (PLY)").disabled).toBe(true);
  expect(reasonOf(downloadButton("Carved envelope (PLY)"))).toBe("A run is in progress");
  expect(downloadButton("Massing (PLY)").disabled).toBe(true);            // the massing is rebuilt too
  service.summary = { carving: CARVING, envelope: { ...ENVELOPE, mesh_file: "export.obj" }, massing: { ...MASSING, export_mesh_file: "plates.obj" } };
  run.send({ type: "run_finished", stages: ["exporting", "massing"], files: [] });
  await settle();
  expect(downloadButton("Carved envelope (OBJ)").disabled).toBe(false);
  expect(downloadButton("Massing (OBJ)").disabled).toBe(false);
  expect(container().querySelector(".download-list .download-note")).toBeNull();     // every file is in the format chosen
});

test("a format change with only the envelope built rebuilds the envelope", async () => {
  const built: Record<PipelineStage, StageState> = { preprocessing: "current", thresholding: "current", exporting: "current", massing: "missing" };
  service = new FakeService(built, CARVING);
  service.summary = { carving: CARVING, envelope: ENVELOPE, massing: null };
  await openWorkspace(service, project(built, { final_mesh_format: "ply" }));
  switchMode("outputs");
  await chooseMeshFormat("stl");
  expect(service.runsStarted).toEqual([["exporting"]]);
});

test("a format change with only the massing built rebuilds the massing", async () => {
  const built: Record<PipelineStage, StageState> = { preprocessing: "current", thresholding: "current", exporting: "missing", massing: "current" };
  service = new FakeService(built, CARVING);
  service.summary = { carving: CARVING, envelope: null, massing: MASSING };
  await openWorkspace(service, project(built, { final_mesh_format: "ply" }));
  switchMode("outputs");
  await chooseMeshFormat("glb");
  expect(service.runsStarted).toEqual([["massing"]]);
});

test("while the carving is locked, a mesh format change is stored but builds nothing, and Outputs says why (M10)", async () => {
  const built: Record<PipelineStage, StageState> = { preprocessing: "current", thresholding: "current", exporting: "current", massing: "current" };
  service = new FakeService(built, CARVING);
  await openWorkspace(service, project(built, { final_mesh_format: "ply" }));
  const lockReason = "Settings changed: run the analysis again before building";
  const formatField = () => container().querySelector('[data-setting="final_mesh_format"]')!;
  switchMode("outputs");
  expect(formatField().textContent).not.toContain(lockReason);

  openProjectSettings();
  service.stages = { preprocessing: "out_of_date", thresholding: "out_of_date", exporting: "out_of_date", massing: "out_of_date" };
  type(voxelSizeField(), "2");
  await waitForTheSave();
  await settle();
  closeProjectSettings();
  expect(formatField().textContent).toContain(lockReason);
  await act(async () => formatField().querySelector<HTMLInputElement>('input[value="obj"]')!.click());
  await settle();
  expect(service.savedValues.at(-1)).toEqual({ final_mesh_format: "obj", voxel_size: 2 });
  expect(service.count("POST /runs")).toBe(0);                  // a run would start with the analysis
});
