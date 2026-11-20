// Develop (design/develop-workspace.md): a panel over the 3D view with the development settings (FAR, coverage, height limit, plot
// area, allocation, keep side) and the building massing's, Build massing, the figures from plates.json, the storeys and the downloads.
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { PipelineStage, StageState } from "../stages";
import { FakeViewerScene } from "../viewer/fake_scene_for_test";
import {
  CARVED, CARVING, FakeService, MASSING, buttonIn, container, endWorkspaceTest, openWorkspace, project, settle, startWorkspaceTest, switchMode,
  typeAndLeave, waitForTheSave,
} from "./project_workspace_for_test";

vi.mock("../viewer/scene", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../viewer/scene")>()), ViewerScene: (await import("../viewer/fake_scene_for_test")).FakeViewerScene,
}));

beforeEach(startWorkspaceTest);
afterEach(endWorkspaceTest);

const BUILT: Record<PipelineStage, StageState> = { preprocessing: "current", thresholding: "current", exporting: "current", massing: "current" };
const PLATES = {
  plates: [{ floor: 0, z_bottom: 0, z_top: 5, area_m2: 500 }, { floor: 1, z_bottom: 5, z_top: 8, area_m2: 380 }],
  floor_area_m2_per_floor: [500, 380], total_floor_area_m2: 880,
  development: { plot_area: 400, max_volume_footprint_m2: 600, floor_area_target: 880, footprint_cap: 300, capacity_m2: 1200,
                 capacity_footprint_m2: 600, capacity_storeys: 3, footprint_m2: 500, storeys: 2, height_m: 8, module_m: 10, binding: "far" },
};
const panel = () => container().querySelector<HTMLElement>(".develop-view")!;
const text = () => panel().textContent!.replace(/\s/g, " ");

async function openDevelop(stages = BUILT, setUp: (service: FakeService) => void = () => {}, settings: Record<string, unknown> = {}): Promise<FakeService> {
  const service = new FakeService(stages, CARVING);
  service.summary = { carving: CARVING, envelope: null, massing: stages.massing === "missing" ? null : MASSING };
  service.platesFile = stages.massing === "missing" ? null : PLATES;
  service.massingOnDisk = stages.massing !== "missing";
  setUp(service);
  await openWorkspace(service, project(stages, settings));
  await switchMode("develop");
  await settle();
  return service;
}

test("Develop shows the development and building massing settings, and Build massing runs the massing alone", async () => {
  const service = await openDevelop(CARVED);
  for (const label of ["Floor area ratio (FAR)", "Plot coverage", "Height limit", "Plot area", "Allocation", "Keep", "Ground floor height"]) {
    expect(text()).toContain(label);
  }
  expect(text()).toContain("Build the massing to see the form and its figures.");
  await act(async () => buttonIn(panel(), "Build massing").click());
  await settle();
  expect(service.runsStarted).toEqual([["massing"]]);
});

test("a built massing shows its figures, its storeys and its downloads, and the view draws it", async () => {
  await openDevelop();
  expect(text()).toContain("This form: 880 m² of floor on 500 m² (125 % of the plot), 2 storeys, 8 m high.");
  expect(text()).toContain("Limited by FAR.");
  expect(text()).toContain("The maximum volume covers 600 m².");          // a mesh maximum volume: the plot area is typed
  expect(panel().querySelector(".storey-table")).not.toBeNull();
  expect([...panel().querySelectorAll(".download-list button")].map((button) => button.textContent)).toEqual(["Building massing (PLY)", "Building massing data (JSON)"]);
  expect(FakeViewerScene.latest!.layersWithObjects()).toContain("building_massing");
});

test("with drawn sites the plot area is their area, said and not asked", async () => {
  await openDevelop(BUILT, (service) => {
    service.siteSource = "sites";
    service.sites = [{ name: "Site 1", points: [[0, 0, 0], [20, 0, 0], [20, 30, 0], [0, 30, 0]], height: 20, base_height: null, holes: [], original: null }];
  });
  expect(text()).toContain("Plot area: 600 m², from the drawn sites");
  expect([...panel().querySelectorAll("label")].some((label) => label.textContent?.startsWith("Plot area"))).toBe(false);
  expect(text()).not.toContain("The maximum volume covers");
});

test("Keep offers Frontage and Interior, and an empty FAR reads no limit", async () => {
  await openDevelop(CARVED);
  const keep = panel().querySelector<HTMLSelectElement>('[data-setting="keep_side"] select')!;
  expect([...keep.options].map((option) => option.textContent)).toEqual(["Frontage", "Interior"]);
  expect(panel().querySelector<HTMLInputElement>('[data-setting="floor_area_ratio"] input[type="number"]')!.placeholder).toBe("no limit");
});

test("emptying FAR in Develop saves it as null, so the stored FAR is cleared, not kept", async () => {
  const service = await openDevelop(CARVED, () => {}, { floor_area_ratio: 2, plot_area: 600 });
  const far = panel().querySelector<HTMLInputElement>('[data-setting="floor_area_ratio"] input[type="number"]')!;
  expect(far.value).toBe("2");
  typeAndLeave(far, "");
  await waitForTheSave();
  await settle();
  expect(service.savedValues.at(-1)).toMatchObject({ floor_area_ratio: null });
});
