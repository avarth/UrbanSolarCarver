// Outputs (design/workspace-modes.md, stage 1): the workspace that holds every file to take away and the mesh format. Envelope has no
// Export step and Develop no download list; Files in Outputs, a format setting to fix and a format run's warnings lead there.
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { FakeWebSocket } from "../api_client/fake_websocket_for_test";
import { FakeViewerScene } from "../viewer/fake_scene_for_test";
import type { PipelineStage, StageState } from "../stages";
import {
  CARVING, ENVELOPE, FakeService, MASSING, NOTHING_RUN, buttonIn, closeProjectSettings, container, endWorkspaceTest, modeFixes, openProjectSettings, openStep,
  openWorkspace, pinnedBar, pressedMode, project, reasonOf, settle, startWorkspaceTest, stepRow, switchMode, type, voxelSizeField, waitForTheSave,
} from "./project_workspace_for_test";

vi.mock("../viewer/scene", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/scene")>()), ViewerScene: (await import("../viewer/fake_scene_for_test")).FakeViewerScene,
}));

let service: FakeService;
beforeEach(startWorkspaceTest);
afterEach(endWorkspaceTest);

const BOTH_BUILT: Record<PipelineStage, StageState> = { preprocessing: "current", thresholding: "current", exporting: "current", massing: "current" };
/** The titles of Envelope's step rows. */
const stepTitles = () => [...container().querySelectorAll(".workspace-panel:not([hidden]) .step-title")].map((title) => title.textContent);
/** The files Outputs offers, by their button's text. */
const downloadLabels = () => [...container().querySelectorAll(".outputs-panel .download-row")]
  .map((row) => `${row.querySelector(".download-name")!.textContent} (${row.querySelector(".download-type")!.textContent})`);
const outputsPanel = () => container().querySelector<HTMLElement>(".outputs-panel");
// A built massing's figures, as Develop reads them from plates.json (the Develop tests' own)
const PLATES = {
  plates: [{ floor: 0, z_bottom: 0, z_top: 5, area_m2: 500 }, { floor: 1, z_bottom: 5, z_top: 8, area_m2: 380 }],
  floor_area_m2_per_floor: [500, 380], total_floor_area_m2: 880,
  development: { plot_area: 400, max_volume_footprint_m2: 600, floor_area_target: 880, footprint_cap: 300, capacity_m2: 1200,
                 capacity_footprint_m2: 600, capacity_storeys: 3, footprint_m2: 500, storeys: 2, height_m: 8, module_m: 10, binding: "far",
                 room_floor_area_m2: 0, within_rules: { floor_area_m2: 880, footprint_m2: 500, storeys: 2, height_m: 8 },
                 per_storey: [{ storey: 0, bottom_m: 0, top_m: 5, floor_m2: 500, extra_m2: 0, cut_m2: 0, received_m2: 0 },
                              { storey: 1, bottom_m: 5, top_m: 8, floor_m2: 380, extra_m2: 0, cut_m2: 0, received_m2: 0 }] },
};
/** Opens Develop's Floor area step unless it is open. */
const openDevelopFloorArea = async () => {
  const header = [...container().querySelectorAll<HTMLButtonElement>(".develop-panel .step-header")]
    .find((candidate) => candidate.querySelector(".step-title")!.textContent === "Floor area")!;
  if (header.getAttribute("aria-expanded") !== "true") await act(async () => header.click());
};
/** The input of the mesh format field that takes the focus (its first choice). */
const meshFormatField = () => container().querySelector('[data-setting="final_mesh_format"] input');

test("Envelope has no Export step and Develop no downloads; Outputs lists the envelope's and the massing's files with the settings and the project", async () => {
  service = new FakeService(BOTH_BUILT, CARVING);
  service.summary = { carving: CARVING, envelope: ENVELOPE, massing: MASSING };
  await openWorkspace(service, project(BOTH_BUILT, { final_mesh_format: "ply" }));
  switchMode("design");
  expect(stepTitles()).toEqual(["Criteria", "Result"]);
  expect(outputsPanel()).toBeNull();
  switchMode("develop");
  expect(container().querySelector(".develop-panel .download-list")).toBeNull();
  switchMode("outputs");
  expect(outputsPanel()!.getAttribute("aria-label")).toBe("Outputs");
  expect(downloadLabels()).toEqual(["Envelope (PLY)", "Massing (PLY)", "Massing data (JSON)", "Settings (YAML)", "Whole project (ZIP)"]);
  expect(outputsPanel()!.querySelector('[data-setting="final_mesh_format"]')).not.toBeNull();
});

test("with neither part built Outputs says why and still offers the mesh format; with one part built it lists that part's files", async () => {
  const carvedOnly: Record<PipelineStage, StageState> = { ...BOTH_BUILT, exporting: "missing", massing: "missing" };
  service = new FakeService(carvedOnly, CARVING);
  await openWorkspace(service, project(carvedOnly, { final_mesh_format: "ply" }));
  switchMode("outputs");
  expect(outputsPanel()!.textContent).toContain("Build the envelope to export it");
  expect(outputsPanel()!.querySelector('[data-setting="final_mesh_format"] input')).not.toBeNull();
  expect(downloadLabels()).toEqual(["Settings (YAML)", "Whole project (ZIP)"]);
  endWorkspaceTest();
  startWorkspaceTest();

  const massingOnly: Record<PipelineStage, StageState> = { ...BOTH_BUILT, exporting: "missing" };
  service = new FakeService(massingOnly, CARVING);
  service.summary = { carving: CARVING, envelope: null, massing: MASSING };
  await openWorkspace(service, project(massingOnly, { final_mesh_format: "ply" }));
  switchMode("outputs");
  expect(outputsPanel()!.textContent).not.toContain("Build the envelope to export it");
  expect(downloadLabels()).toEqual(["Massing (PLY)", "Massing data (JSON)", "Settings (YAML)", "Whole project (ZIP)"]);
});

test("Outputs draws the envelope with the context, terrain and base image, and no Envelope panel", async () => {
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
const downloadButton = (label: string) => [...container().querySelectorAll<HTMLButtonElement>(".download-row")]
  .find((row) => row.getAttribute("aria-label")!.startsWith(`Download ${label}`))!;

test("the 3D view and Outputs use the envelope file that was built, not a format stored since without a build", async () => {
  const built: Record<PipelineStage, StageState> = { preprocessing: "current", thresholding: "current", exporting: "out_of_date", massing: "missing" };
  service = new FakeService(built, CARVING);
  service.summary = { carving: CARVING, envelope: ENVELOPE, massing: null };          // export.ply on disk
  await openWorkspace(service, project(built, { final_mesh_format: "obj" }));                  // OBJ stored while Carving was locked
  const envelopeRequests = service.requests.filter((request) => request.includes("/run/files/exporting/"));
  expect(envelopeRequests).toEqual(["GET /run/files/exporting/export.ply"]);
  switchMode("outputs");
  const envelopeDownload = container().querySelector(".download-list li")!;
  expect(envelopeDownload.textContent).toBe("EnvelopePLYOut of dateSaved as PLY. The next envelope build saves OBJ.");
});

test("a format change rebuilds both parts that exist; while it runs their old files wait: the run removes them, so a download would find none", async () => {
  const built: Record<PipelineStage, StageState> = { preprocessing: "current", thresholding: "current", exporting: "current", massing: "current" };
  service = new FakeService(built, CARVING);
  service.summary = { carving: CARVING, envelope: ENVELOPE, massing: MASSING };
  await openWorkspace(service, project(built, { final_mesh_format: "ply" }));
  switchMode("outputs");
  expect(downloadButton("Envelope (PLY)").disabled).toBe(false);
  await chooseMeshFormat("obj");
  expect(service.runsStarted).toEqual([["exporting", "massing"]]);
  const run = FakeWebSocket.opened[0];
  run.send({ type: "stage_progress", stage: "exporting", done: 0, total: 1 });
  await settle();
  expect(downloadButton("Envelope (PLY)").disabled).toBe(true);
  expect(reasonOf(downloadButton("Envelope (PLY)"))).toBe("A run is in progress");
  expect(downloadButton("Massing (PLY)").disabled).toBe(true);            // the massing is rebuilt too
  service.summary = { carving: CARVING, envelope: { ...ENVELOPE, mesh_file: "export.obj" }, massing: { ...MASSING, export_mesh_file: "plates.obj" } };
  run.send({ type: "run_finished", stages: ["exporting", "massing"], files: [] });
  await settle();
  expect(downloadButton("Envelope (OBJ)").disabled).toBe(false);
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
  const lockReason = "The settings changed. Run the analysis again before building.";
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

test("Files in Outputs, in Envelope once the envelope is built and in Develop once the massing is, switches to Outputs", async () => {
  service = new FakeService(BOTH_BUILT, CARVING);
  service.summary = { carving: CARVING, envelope: ENVELOPE, massing: MASSING };
  service.platesFile = PLATES;
  await openWorkspace(service, project(BOTH_BUILT));
  openStep("Result");
  act(() => buttonIn(stepRow("Result"), "Download files in Outputs").click());
  expect(pressedMode()).toBe("outputs");
  switchMode("develop");
  await settle();
  await openDevelopFloorArea();
  act(() => buttonIn(container().querySelector(".develop-panel")!, "Download files in Outputs").click());
  expect(pressedMode()).toBe("outputs");
});

test("before a build, Envelope offers no Files in Outputs", async () => {
  const carvedOnly: Record<PipelineStage, StageState> = { ...BOTH_BUILT, exporting: "missing", massing: "missing" };
  service = new FakeService(carvedOnly, CARVING);
  await openWorkspace(service, project(carvedOnly));
  openStep("Result");
  expect(buttonIn(stepRow("Result"), "Download files in Outputs")).toBeUndefined();
});

test("a mesh format error marks Outputs on the switch, and the reason in Criteria's pinned bar opens Outputs on the format field", async () => {
  service = new FakeService(BOTH_BUILT, CARVING);
  service.summary = { carving: CARVING, envelope: ENVELOPE, massing: MASSING };
  service.configErrorsOf = (values) => ("final_mesh_format" in values ? [{ field: "final_mesh_format", message: "Not a format this version writes" }] : null);
  await openWorkspace(service, project(BOTH_BUILT, { final_mesh_format: "ply" }));
  expect(modeFixes()).toEqual({ inputs: 0, outputs: 0 });
  switchMode("outputs");
  await chooseMeshFormat("obj");
  expect(modeFixes()).toEqual({ inputs: 0, outputs: 1 });
  expect(outputsPanel()!.querySelector('[data-setting="final_mesh_format"] .setting-error')).not.toBeNull();
  switchMode("design");                         // Envelope opens on Criteria
  // The analysis is current, so the pinned bar holds Build envelope, with the reason the setting gives
  expect(reasonOf(buttonIn(pinnedBar(), "Build envelope"))).toBe("Fix the mesh file format in Outputs to run the analysis");
  act(() => buttonIn(pinnedBar(), "Open Outputs").click());
  await settle();
  expect(pressedMode()).toBe("outputs");
  expect(document.activeElement).toBe(meshFormatField());
});

test("the warnings of a run started by a format change are shown in Outputs, not on an Envelope step", async () => {
  service = new FakeService(BOTH_BUILT, CARVING);
  service.summary = { carving: CARVING, envelope: ENVELOPE, massing: MASSING };
  await openWorkspace(service, project(BOTH_BUILT, { final_mesh_format: "ply" }));
  switchMode("outputs");
  await chooseMeshFormat("obj");
  const run = FakeWebSocket.opened[0];
  run.send({ type: "issue", stage: "exporting", code: "w", message: "2 faces dropped" });
  run.send({ type: "run_finished", stages: ["exporting", "massing"], files: [] });
  await settle();
  expect(outputsPanel()!.textContent).toContain("Warnings2 faces dropped");         // the format run's own feedback, under the format
  switchMode("design");
  for (const title of ["Site", "Criteria", "Result"]) expect(stepRow(title).querySelector(".step-summary")?.textContent ?? "", title).not.toContain("warning");
});

test("a format change the service refuses to save says so in Outputs, with Save again", async () => {
  service = new FakeService(BOTH_BUILT, CARVING);
  service.summary = { carving: CARVING, envelope: ENVELOPE, massing: MASSING };
  service.refuseSavesWith = 409;
  await openWorkspace(service, project(BOTH_BUILT, { final_mesh_format: "ply" }));
  switchMode("outputs");
  await chooseMeshFormat("obj");
  expect(outputsPanel()!.querySelector(".save-failure")!.textContent).toContain("The last change to the settings was not saved.");
  expect(service.runsStarted).toEqual([]);
});

test("in a project with nothing run, Outputs says to build the envelope and nothing about changed settings", async () => {
  service = new FakeService(NOTHING_RUN, null);
  await openWorkspace(service, project(NOTHING_RUN));
  switchMode("outputs");
  expect(outputsPanel()!.textContent).toContain("Build the envelope to export it");
  expect(outputsPanel()!.textContent).not.toContain("Settings changed");
});

test("a Go to link in a format run's failure, shown in Outputs, switches to Envelope and focuses the setting", async () => {
  service = new FakeService(BOTH_BUILT, CARVING);
  service.summary = { carving: CARVING, envelope: ENVELOPE, massing: MASSING };
  await openWorkspace(service, project(BOTH_BUILT, { final_mesh_format: "ply" }));
  switchMode("outputs");
  await chooseMeshFormat("obj");
  FakeWebSocket.opened[0].send({ type: "run_failed", error_type: "ConfigError", message: "invalid",
                                 field_errors: [{ field: "max_slope_deg", message: "Input should be less than 90" }] });
  await settle();
  act(() => buttonIn(outputsPanel()!, "Go to steepest slope of the envelope").click());
  await settle();
  expect(pressedMode()).toBe("design");
  expect(container().querySelector('[data-setting="max_slope_deg"]')!.contains(document.activeElement)).toBe(true);
});

test("Files in Outputs moves the keyboard focus to the Outputs heading", async () => {
  service = new FakeService(BOTH_BUILT, CARVING);
  service.summary = { carving: CARVING, envelope: ENVELOPE, massing: MASSING };
  await openWorkspace(service, project(BOTH_BUILT));
  openStep("Result");
  act(() => buttonIn(stepRow("Result"), "Download files in Outputs").click());
  await settle();
  expect(document.activeElement).toBe(outputsPanel()!.querySelector(".outputs-title"));
});

const reportCard = () => [...container().querySelectorAll<HTMLElement>(".outputs-panel .output-card")].find((card) => card.querySelector("h3")!.textContent === "Report")!;
const generateReport = async (label = "Generate report") => {
  await act(async () => buttonIn(reportCard(), label).click());
  await settle();
};
const reportFrame = () => container().querySelector<HTMLIFrameElement>(".run-report-panel iframe");

test("the Report card is under the Data card, also with nothing built; the report generated opens over the view, and Download there saves '<project> report.html'", async () => {
  service = new FakeService(NOTHING_RUN, null);
  await openWorkspace(service, project(NOTHING_RUN));
  await switchMode("outputs");
  await settle();
  const cards = [...container().querySelectorAll(".outputs-panel .output-card")];
  expect(cards.map((card) => card.querySelector("h3")!.textContent)).toEqual(["3D models", "Data", "Report"]);
  expect(container().querySelector(".run-report-panel")).toBeNull();
  await generateReport();
  const panel = container().querySelector<HTMLElement>(".run-report-panel")!;
  expect([...panel.querySelectorAll("button")].map((button) => button.textContent)).toEqual(["Print or save as PDF", "Download Word", "Download HTML", "Close"]);
  expect(reportFrame()!.getAttribute("sandbox")).toBe("allow-same-origin allow-modals");       // nothing in the document runs
  const shown = reportFrame()!.getAttribute("srcdoc")!;
  expect(shown).toContain("<h1>p</h1>");
  expect(shown).toContain("The envelope has not been built.");
  expect(shown).toContain("volume.obj");
  const created = vi.fn((_blob: Blob) => "blob:report");
  const revoked = vi.fn();
  vi.stubGlobal("URL", Object.assign(Object.create(URL), { createObjectURL: created, revokeObjectURL: revoked }));
  const clicked: string[] = [];
  // In the page when clicked, and its address kept for a while: Firefox starts the download later
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    clicked.push(`${this.download} ${this.isConnected}`);
  });
  act(() => buttonIn(panel, "Download HTML").click());
  expect(clicked).toEqual(["p report.html true"]);
  expect(revoked).not.toHaveBeenCalled();
  expect(await created.mock.calls[0][0].text()).toBe(shown);       // the file is what is shown
  await act(async () => buttonIn(panel, "Download Word").click());
  await settle();
  expect(clicked[1]).toBe("p report.docx true");
  // A link of the contents goes to its heading: in the frame its address would be read as one of the app's
  const page = document.implementation.createHTMLDocument();
  page.body.innerHTML = `<a href="#part"><b>Part</b></a><h2 id="part">Part</h2>`;
  const shownPart = vi.fn();
  page.querySelector("h2")!.scrollIntoView = shownPart;
  Object.defineProperty(reportFrame()!, "contentDocument", { configurable: true, value: page });
  act(() => { reportFrame()!.dispatchEvent(new Event("load")); });
  const followed = new MouseEvent("click", { bubbles: true, cancelable: true });
  page.querySelector("b")!.dispatchEvent(followed);
  expect([shownPart.mock.calls.length, followed.defaultPrevented]).toEqual([1, true]);
  const printed = vi.fn();
  reportFrame()!.contentWindow!.print = printed;
  act(() => buttonIn(panel, "Print or save as PDF").click());
  expect(printed).toHaveBeenCalledOnce();
  act(() => buttonIn(panel, "Close").click());
  expect(container().querySelector(".run-report-panel")).toBeNull();
  click.mockRestore();
  vi.unstubAllGlobals();
});

test("with the parts built the report has their figures and pictures, and nothing of the engine's log", async () => {
  service = new FakeService(BOTH_BUILT, CARVING);
  service.summary = { carving: CARVING, envelope: { ...ENVELOPE, mesh_file: "export.obj" }, massing: MASSING };      // the fake serves an OBJ envelope
  await openWorkspace(service, project(BOTH_BUILT));
  await switchMode("outputs");
  await settle();
  await generateReport();
  const shown = reportFrame()!.getAttribute("srcdoc")!;
  expect(shown).toContain("Carved envelope (white) within the maximum volume");
  expect(shown).toMatch(/<img src="data:/);
  expect(service.requests).not.toContain("GET /run/files/run_report.md");
});

test("a report is written only when asked for: a run leaves it as it is, and it opens again as it was until it is generated again", async () => {
  service = new FakeService(BOTH_BUILT, CARVING);
  service.summary = { carving: CARVING, envelope: { ...ENVELOPE, mesh_file: "export.obj" }, massing: MASSING };
  await openWorkspace(service, project(BOTH_BUILT, { final_mesh_format: "obj" }));
  await switchMode("outputs");
  await settle();
  expect(buttonIn(reportCard(), "Open report")).toBeUndefined();
  await generateReport();
  const first = reportFrame()!.getAttribute("srcdoc")!;
  act(() => buttonIn(container().querySelector<HTMLElement>(".run-report-panel")!, "Close").click());
  expect(reportCard().textContent).toMatch(/Generated at \d\d:\d\d\. Later changes are not in it\./);

  await chooseMeshFormat("stl");
  expect(buttonIn(reportCard(), "Generate again").disabled).toBe(true);
  expect(reasonOf(buttonIn(reportCard(), "Generate again"))).toBe("A run is in progress");
  service.summary = { carving: CARVING, envelope: null, massing: MASSING };
  FakeWebSocket.opened[0].send({ type: "run_finished", stages: ["exporting", "massing"], files: [] });
  await settle();
  act(() => buttonIn(reportCard(), "Open report").click());
  expect(reportFrame()!.getAttribute("srcdoc")).toBe(first);
  await generateReport("Generate again");
  expect(reportFrame()!.getAttribute("srcdoc")).not.toBe(first);
});

test("the pictures have the standard view until one is taken from the screen, which the project keeps; Reset goes back", async () => {
  service = new FakeService(BOTH_BUILT, CARVING);
  service.summary = { carving: CARVING, envelope: { ...ENVELOPE, mesh_file: "export.obj" }, massing: MASSING };
  await openWorkspace(service, project(BOTH_BUILT));
  await switchMode("outputs");
  await settle();
  const words = () => reportCard().querySelector(".report-view-words")!.textContent;
  expect(words()).toBe("From the south-west (standard)");
  expect(buttonIn(reportCard(), "Reset")).toBeUndefined();
  FakeViewerScene.viewsShown = [];
  await generateReport();
  expect(FakeViewerScene.viewsShown).toEqual([]);
  act(() => buttonIn(container().querySelector<HTMLElement>(".run-report-panel")!, "Close").click());

  await act(async () => buttonIn(reportCard(), "Use current view").click());
  expect(words()).toBe("From the east");
  const { view } = service.reportViews[0];
  expect(view!.position.map((value, axis) => value - view!.target[axis])).toEqual([100, 0, 20]);
  await generateReport("Generate again");
  expect(FakeViewerScene.viewsShown.length).toBeGreaterThan(0);
  expect(FakeViewerScene.viewsShown[0]).toEqual({ position: [100, 0, 20], target: [0, 0, 0] });
  act(() => buttonIn(container().querySelector<HTMLElement>(".run-report-panel")!, "Close").click());

  await act(async () => buttonIn(reportCard(), "Reset").click());
  expect(service.reportViews.at(-1)).toEqual({ view: null });
  expect(words()).toBe("From the south-west (standard)");
  service.refusesReportViews = true;                      // not stored: the view shown is the project's again
  await act(async () => buttonIn(reportCard(), "Use current view").click());
  await settle();
  expect(words()).toBe("From the south-west (standard)");
});

test("a report opened in Outputs is not over Envelope's view after a switch", async () => {
  service = new FakeService(BOTH_BUILT, CARVING);
  service.summary = { carving: CARVING, envelope: ENVELOPE, massing: MASSING };
  await openWorkspace(service, project(BOTH_BUILT));
  await switchMode("outputs");
  await settle();
  await generateReport();
  expect(container().querySelector(".run-report-panel")).not.toBeNull();
  await switchMode("design");
  await settle();
  expect(container().querySelector(".run-report-panel")).toBeNull();
});
