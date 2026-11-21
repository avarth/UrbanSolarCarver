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
const stepHeader = (title: string) =>
  [...panel().querySelectorAll<HTMLButtonElement>(".step-header")].find((header) => header.querySelector(".step-title")!.textContent === title)!;
/** Opens Develop's step *title* (Plot, Form, Floors, Massing) unless it is open. */
async function openStep(title: string) {
  if (stepHeader(title).getAttribute("aria-expanded") !== "true") await act(async () => stepHeader(title).click());
}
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

test("Develop is in steps as Carve: Plot, Form, Floors and Massing, one open at a time, with Build massing pinned under them", async () => {
  const service = await openDevelop(CARVED);
  expect([...panel().querySelectorAll(".step-title")].map((title) => title.textContent)).toEqual(["Plot", "Form", "Floors", "Massing"]);
  expect(stepHeader("Plot").getAttribute("aria-expanded")).toBe("true");                 // nothing built: the rules first
  const steps: [string, string[]][] = [["Plot", ["Floor area ratio (FAR)", "Plot coverage", "Height limit", "Plot area"]],
                                       ["Form", ["Height or spread", "Keep"]], ["Floors", ["Ground floor height", "Grid module", "Floors rest on floors below"]]];
  for (const [title, labels] of steps) {
    await openStep(title);
    for (const label of labels) expect(text()).toContain(label);
  }
  expect(text()).not.toContain("Floor area ratio (FAR)");                                  // one step open at a time
  expect(stepHeader("Massing").textContent).toContain("Not built");
  await openStep("Massing");
  expect(text()).toContain("Build the massing to see the form and its figures.");
  expect(panel().querySelector(".step-pinned-action")!.textContent).toContain("Build massing");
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
  expect(panel().querySelector(".develop-key-form")!.textContent!.replace(/\s/g, " ")).toBe("This form: 880 m² on 500 m² (125 % of the plot), 2 storeys, 8 m high.");
  expect(text()).not.toContain("The maximum volume covers");             // the plot area is the maximum volume's footprint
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
  await openStep("Plot");
  expect(text()).toContain("Plot area: 600 m², from the drawn sites");
  expect([...panel().querySelectorAll("label")].some((label) => label.textContent?.startsWith("Plot area"))).toBe(false);
  expect(text()).not.toContain("The maximum volume covers");
});

test("FAR, coverage and height limit are plain number fields, and each step's summary says its values", async () => {
  await openDevelop(CARVED, () => {}, { floor_area_ratio: 2.5, site_coverage: 0.6 });
  for (const name of ["floor_area_ratio", "site_coverage", "height_limit"]) {
    expect(panel().querySelector(`[data-setting="${name}"] input[type="range"]`), name).toBeNull();
    expect(panel().querySelector(`[data-setting="${name}"] input[type="number"]`), name).not.toBeNull();
  }
  await openStep("Massing");
  expect(stepHeader("Plot").textContent).toContain("FAR 2.5, coverage 60 %, no height limit");
  expect(stepHeader("Form").textContent).toContain("Between, keep frontage");
  expect(stepHeader("Floors").textContent).toMatch(/m module, ground floor .* m, upper floors .* m/);
});

const TWO_SITES = [
  { name: "Site 1", points: [[0, 0, 0], [20, 0, 0], [20, 30, 0], [0, 30, 0]], height: 20, base_height: null, holes: [], original: null },
  { name: "Site 2", points: [[40, 0, 0], [50, 0, 0], [50, 10, 0], [40, 10, 0]], height: 20, base_height: null, holes: [], original: null },
];
const withTwoSites = (service: FakeService) => { service.siteSource = "sites"; service.sites = TWO_SITES; };
const ruleSwitch = () => [...panel().querySelectorAll<HTMLButtonElement>(".develop-site-rules .setting-segmented button")];

test("with drawn sites the rules apply to all sites as one plot until each site is chosen; then each site has its own row", async () => {
  const service = await openDevelop(CARVED, withTwoSites, { floor_area_ratio: 2, site_coverage: 0.5 });
  expect(ruleSwitch().map((button) => [button.textContent, button.getAttribute("aria-pressed")]))
    .toEqual([["All sites as one plot", "true"], ["Each site", "false"]]);
  expect(text()).toContain("Plot area: 700 m², from the drawn sites");
  await act(async () => ruleSwitch()[1].click());
  await waitForTheSave();
  await settle();
  // every site starts from the shared values, kept as its own
  expect(service.savedValues.at(-1)).toMatchObject({
    rules_per_site: true,
    site_rules: { "Site 1": { floor_area_ratio: 2, site_coverage: 0.5, height_limit: null },
                  "Site 2": { floor_area_ratio: 2, site_coverage: 0.5, height_limit: null } },
  });
  expect(panel().querySelector('[data-setting="floor_area_ratio"]')).toBeNull();          // the shared fields give way to the rows
  const rows = [...panel().querySelectorAll(".develop-site-rules-table tbody tr:not(.develop-site-rules-all)")];
  expect(rows.map((row) => row.querySelector("th")!.textContent!.replace(/\s/g, " "))).toEqual(["Site 1600 m²", "Site 2100 m²"]);
  const coverage = rows[1].querySelectorAll<HTMLInputElement>("input")[1];
  expect(coverage.value).toBe("50");
  typeAndLeave(coverage, "80");
  await waitForTheSave();
  await settle();
  expect(service.savedValues.at(-1)).toMatchObject({ site_rules: { "Site 2": { floor_area_ratio: 2, site_coverage: 0.8, height_limit: null } } });
  // The All sites row: coverage now differs, so it reads mixed; a height typed there goes into every site, each keeping its own values
  const all = () => [...panel().querySelectorAll<HTMLInputElement>(".develop-site-rules-all input")];
  expect(all().map((input) => [input.value, input.placeholder])).toEqual([["2", "none"], ["", "mixed"], ["", "none"]]);
  typeAndLeave(all()[2], "24");
  await waitForTheSave();
  await settle();
  expect(service.savedValues.at(-1)).toMatchObject({ site_rules: {
    "Site 1": { floor_area_ratio: 2, site_coverage: 0.5, height_limit: 24 }, "Site 2": { floor_area_ratio: 2, site_coverage: 0.8, height_limit: 24 } } });
  expect(all()[2].value).toBe("24");
});

test("with rules per site the results add a row per site: what FAR permits, what its form reaches, what the envelope cuts, the limit", async () => {
  const sites = [
    { name: "Site 1", plot_area: 600, floor_area_target: 1200, footprint_cap: null, floor_area_m2: 1190, binding: "far", envelope_cut: null },
    { name: "Site 2", plot_area: 100, floor_area_target: 600, footprint_cap: null, floor_area_m2: 300, binding: "envelope",
      envelope_cut: { floor_area_m2: 300, still_short_m2: 0 } },
  ];
  await openDevelop(BUILT, (service) => {
    withTwoSites(service);
    service.platesFile = { ...PLATES, development: { ...PLATES.development, sites } };
  }, { rules_per_site: true });
  const rows = [...panel().querySelectorAll(".develop-sites-table tbody tr")].map((row) =>
    [...row.children].map((cell) => cell.textContent!.replace(/\s/g, " ")));
  expect(rows).toEqual([["Site 1", "1 200", "1 190", "", "FAR"], ["Site 2", "600", "300", "300", "envelope"]]);
  expect(panel().querySelectorAll(".develop-site-short")).toHaveLength(1);
});

test("the steps hold their settings without group headings or folds; Keep is a two-way switch", async () => {
  const service = await openDevelop(CARVED);
  expect(panel().querySelectorAll(".setting-group-title")).toHaveLength(0);
  await openStep("Floors");
  expect(panel().querySelector('[data-setting="plate_stacking"]')).not.toBeNull();     // the less used settings are not folded
  expect(panel().querySelector(".setting-fold")).toBeNull();
  await openStep("Form");
  const keep = [...panel().querySelectorAll<HTMLButtonElement>('[data-setting="keep_side"] .setting-segmented button')];
  expect(keep.map((button) => [button.textContent, button.getAttribute("aria-pressed")])).toEqual([["Frontage", "true"], ["Interior", "false"]]);
  await act(async () => keep[1].click());
  await waitForTheSave();
  await settle();
  expect(service.savedValues.at(-1)).toMatchObject({ keep_side: "interior" });
});

test("height or spread is five steps drawn as silhouettes, from tall and compact to low and spread", async () => {
  const service = await openDevelop(CARVED);
  await openStep("Form");
  const steps = [...panel().querySelectorAll<HTMLButtonElement>('[data-setting="allocation"] .shape-step')];
  expect(steps.map((step) => step.getAttribute("aria-pressed"))).toEqual(["false", "false", "true", "false", "false"]);    // 0.5
  expect(steps.every((step) => step.querySelector("svg rect") !== null)).toBe(true);
  expect(steps[0].getAttribute("aria-label")).toBe("Tallest: the smallest footprint");
  expect([...panel().querySelectorAll('[data-setting="allocation"] .setting-slider-ends span')].map((end) => end.textContent))
    .toEqual(["Tall and compact", "Low and spread"]);
  await act(async () => steps[4].click());
  await waitForTheSave();
  await settle();
  expect(service.savedValues.at(-1)).toMatchObject({ allocation: 1 });
});

test("the plot area is the maximum volume's footprint, or another value typed after the switch", async () => {
  const service = await openDevelop();
  await openStep("Plot");
  const switchButtons = () => [...panel().querySelectorAll<HTMLButtonElement>('[data-setting="plot_area"] .setting-segmented button')];
  expect(switchButtons().map((button) => [button.textContent, button.getAttribute("aria-pressed")]))
    .toEqual([["Max volume footprint", "true"], ["Another value", "false"]]);
  expect(text()).toContain("600 m², the maximum volume's footprint.");
  await act(async () => switchButtons()[1].click());
  await waitForTheSave();
  await settle();
  expect(service.savedValues.at(-1)).toMatchObject({ plot_area: 600 });                 // typing starts from the footprint
  expect(panel().querySelector<HTMLInputElement>('[data-setting="plot_area"] input[type="number"]')!.value).toBe("600");
  await act(async () => switchButtons()[0].click());
  await waitForTheSave();
  await settle();
  expect(service.savedValues.at(-1)).toMatchObject({ plot_area: null });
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

test("FAR beyond the envelope: the verdict says how much is short, the key says what the envelope cuts, drawn in red, and the room left, in green", async () => {
  const envelope_cut = { floor_area_m2: 920, still_short_m2: 0 };
  await openDevelop(BUILT, (service) => {
    service.platesFile = { ...PLATES, development: { ...PLATES.development, floor_area_target: 1800, capacity_m2: 1200, binding: "envelope", envelope_cut,
                                                     room_floor_area_m2: 320 } };
    service.outsideOnDisk = true;
    service.roomOnDisk = true;
  });
  const verdict = panel().querySelector(".develop-verdict")!;
  expect(verdict.classList.contains("develop-verdict-short")).toBe(true);
  expect(verdict.textContent!.replace(/\s/g, " ")).toBe("This form reaches 880 of the 1 800 m² FAR permits: 920 m² short. Limited by the envelope.");
  expect(panel().querySelector(".develop-key-outside")!.textContent!.replace(/\s/g, " ")).toBe(
    "Cut by the envelope: 920 m², the floors this form needs beyond the envelope to reach FAR.");
  expect(panel().querySelector(".develop-key-room")!.textContent!.replace(/\s/g, " ")).toBe(
    "Room left: 320 m² more fits in the envelope within coverage, if FAR allowed it.");
  expect(FakeViewerScene.latest!.layersWithObjects()).toEqual(expect.arrayContaining(["massing_outside", "massing_room"]));
  // The view's legend says what each colour is, whichever step is open
  const legend = container().querySelector(".viewer-massing-legend")!;
  expect([...legend.querySelectorAll("li")].map((item) => item.textContent!.replace(/\s/g, " "))).toEqual([
    "This form: built within the rules and the envelope, darker by storey.",
    "Room left: more fits in the envelope within coverage and the height limit, if FAR allowed it.",
    "Cut by the envelope: the floors this form needs beyond the envelope to reach FAR.",
  ]);
});
