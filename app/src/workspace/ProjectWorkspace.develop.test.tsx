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
  const tiles = [...panel().querySelectorAll(".number-tile")].map((tile) => tile.textContent!.replace(/\s/g, " "));
  expect(tiles).toEqual(["FAR permits880 m²", "Envelope holds1 200 m²", "This form880 m²"]);
  expect(panel().querySelector(".develop-verdict")!.textContent!.replace(/\s/g, " ")).toBe(
    "This form reaches 880 of the 880 m² FAR permits. The envelope holds 320 m² more than FAR permits. Limited by FAR.");
  expect(text()).toContain("This form: 500 m² footprint (125 % of the plot), 2 storeys, 8 m high.");
  expect(text()).toContain("The maximum volume covers 600 m².");          // a mesh maximum volume: the plot area is typed
  const storeys = panel().querySelector<HTMLDetailsElement>("details.develop-storeys")!;
  expect(storeys.open).toBe(false);                                       // the table of storeys is folded
  expect(storeys.querySelector(".storey-table")).not.toBeNull();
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

test("the settings come as Rules and Form, with the building massing folded; Keep is a two-way switch and Allocation reads Vertical to Spread", async () => {
  const service = await openDevelop(CARVED);
  expect([...panel().querySelectorAll(".setting-group-title")].map((title) => title.textContent)).toEqual(["Rules", "Form", "Building massing"]);
  const massing = panel().querySelector<HTMLDetailsElement>("details.develop-massing-settings")!;
  expect(massing.open).toBe(false);
  expect(massing.querySelector('[data-setting="ground_floor_height"]')).not.toBeNull();
  const keep = [...panel().querySelectorAll<HTMLButtonElement>('[data-setting="keep_side"] .setting-segmented button')];
  expect(keep.map((button) => [button.textContent, button.getAttribute("aria-pressed")])).toEqual([["Frontage", "true"], ["Interior", "false"]]);
  await act(async () => keep[1].click());
  await waitForTheSave();
  await settle();
  expect(service.savedValues.at(-1)).toMatchObject({ keep_side: "interior" });
  expect([...panel().querySelectorAll('[data-setting="allocation"] .setting-slider-ends span')].map((end) => end.textContent)).toEqual(["Vertical", "Spread"]);
});

test("an empty FAR reads no limit", async () => {
  await openDevelop(CARVED);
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

test("FAR beyond the envelope: the verdict says how much is short, the form FAR asks is said, and its part outside is drawn in red", async () => {
  const site_form = { floor_area_m2: 1800, footprint_m2: 500, storeys: 4, height_m: 14, outside_floor_area_m2: 600, outside_share: 1 / 3, binding: "far" };
  await openDevelop(BUILT, (service) => {
    service.platesFile = { ...PLATES, development: { ...PLATES.development, floor_area_target: 1800, capacity_m2: 1200, binding: "envelope", site_form } };
    service.outsideOnDisk = true;
  });
  const verdict = panel().querySelector(".develop-verdict")!;
  expect(verdict.classList.contains("develop-verdict-short")).toBe(true);
  expect(verdict.textContent!.replace(/\s/g, " ")).toBe("This form reaches 880 of the 1 800 m² FAR permits: 920 m² short. Limited by the envelope.");
  expect(panel().querySelector(".develop-outside")!.textContent!.replace(/\s/g, " ")).toContain(
    "To reach FAR, a form of 1 800 m² in 4 storeys, 14 m high: 600 m² of it (33 %) lies outside the carved envelope, in red.");
  expect(FakeViewerScene.latest!.layersWithObjects()).toContain("massing_outside");
});
