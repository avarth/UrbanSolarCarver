// Develop: a panel over the 3D view with the development settings (FAR, coverage, height limit, plot
// area, allocation, keep side) and the building massing's, Build massing, the figures from plates.json, the storeys and the downloads.
import { act } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { PipelineStage, StageState } from "../stages";
import { FakeWebSocket } from "../api_client/fake_websocket_for_test";
import { FakeViewerScene } from "../viewer/fake_scene_for_test";
import {
  CARVED, CARVING, FakeService, MASSING, NOTHING_RUN, buttonIn, container, dimmedLayers, endWorkspaceTest, openWorkspace, project, settle, startWorkspaceTest, switchMode,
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
                 capacity_footprint_m2: 600, capacity_storeys: 3, footprint_m2: 500, storeys: 2, height_m: 8, module_m: 10, binding: "far", counted_short_m2: 0,
                 room_floor_area_m2: 0, within_rules: { floor_area_m2: 880, footprint_m2: 500, storeys: 2, height_m: 8 },
                 per_storey: [{ storey: 0, bottom_m: 0, top_m: 5, floor_m2: 500, extra_m2: 0, cut_m2: 0, received_m2: 0 },
                              { storey: 1, bottom_m: 5, top_m: 8, floor_m2: 380, extra_m2: 0, cut_m2: 0, received_m2: 0 }] },
};
const panel = () => container().querySelector<HTMLElement>(".develop-view")!;
const stepHeader = (title: string) =>
  [...panel().querySelectorAll<HTMLButtonElement>(".step-header")].find((header) => header.querySelector(".step-title")!.textContent === title)!;
/** Opens Develop's step *title* (Rules, Massing, Floor area) unless it is open. */
async function openStep(title: string) {
  if (stepHeader(title).getAttribute("aria-expanded") !== "true") await act(async () => stepHeader(title).click());
}
const text = () => panel().textContent!.replace(/\s/g, " ");

async function openDevelop(stages = BUILT, setUp: (service: FakeService) => void = () => {}, settings: Record<string, unknown> = {}): Promise<FakeService> {
  window.localStorage.removeItem("usc.develop.unit");                    // each test starts in the default unit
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

test("Develop is in steps as Envelope: Rules, Massing and Floor area, one open at a time, with Build massing pinned under them", async () => {
  const service = await openDevelop(CARVED);
  expect([...panel().querySelectorAll(".step-title")].map((title) => title.textContent)).toEqual(["Rules", "Massing", "Floor area"]);
  expect(stepHeader("Rules").getAttribute("aria-expanded")).toBe("true");                // nothing built: the rules first
  for (const label of ["FAR", "Site coverage", "Height limit", "Site area"]) expect(text()).toContain(label);
  expect(text()).not.toContain("Vertical vs spread development");      // picked among the five options once built, not set before
  expect(stepHeader("Floor area").textContent).toContain("Not built");
  await openStep("Massing");
  expect(text()).not.toContain("FAR");                                  // one step open at a time
  for (const label of ["Ground floor height", "Grid module", "Floors rest on floors below"]) expect(text()).toContain(label);
  await openStep("Floor area");
  expect(text()).toContain("Build the massing to see its floor area.");
  expect(panel().querySelector(".step-pinned-action")!.textContent).toContain("Build massing");
  await act(async () => buttonIn(panel(), "Build massing").click());
  await settle();
  expect(service.runsStarted).toEqual([["massing"]]);
});

test("the Go to link of a massing warning opens the step that holds the setting and focuses its field", async () => {
  await openDevelop();
  await openStep("Rules");
  await act(async () => buttonIn(panel(), "Build massing").click());
  await settle();
  FakeWebSocket.opened[0].send({ type: "issue", stage: "massing", code: "no_plates_fit", message: "No floor plates fit the envelope." });
  FakeWebSocket.opened[0].send({ type: "run_finished" });
  await settle();
  act(() => buttonIn(panel(), "Go to grid module").click());
  await settle();
  expect(stepHeader("Massing").getAttribute("aria-expanded")).toBe("true");
  expect(panel().querySelector('[data-setting="min_plate_dimension"]')!.contains(document.activeElement)).toBe(true);
});

test("a warning of a massing built in Develop is not counted on Envelope's Result step, which does not show it", async () => {
  await openDevelop();
  await act(async () => buttonIn(panel(), "Build massing").click());
  await settle();
  FakeWebSocket.opened[0].send({ type: "issue", stage: "massing", code: "no_plates_fit", message: "No floor plates fit the envelope." });
  FakeWebSocket.opened[0].send({ type: "run_finished" });
  await settle();
  expect(panel().textContent).toContain("No storey of the massing fits the envelope");
  await switchMode("design");
  await settle();
  expect(container().querySelector(".workspace-panel:not([hidden])")!.textContent).not.toContain("1 warning");
});

test("a save that failed is said in the Develop panel, with Save again", async () => {
  const service = await openDevelop(CARVED);
  service.refuseSavesWith = 409;
  await typeAndLeave(panel().querySelector<HTMLInputElement>('[data-setting="floor_area_ratio"] input')!, "2");
  await waitForTheSave();
  await settle();
  const notice = container().querySelector(".develop-panel .save-failure");
  expect(notice?.textContent).toContain("The last change to the settings was not saved.");
  expect(buttonIn(notice as HTMLElement, "Save again")).toBeTruthy();
});

test("on a project never analysed Build massing says to run the analysis, not that settings changed", async () => {
  await openDevelop(NOTHING_RUN);
  const pinned = panel().querySelector(".step-pinned-action")!;
  expect(buttonIn(panel(), "Build massing").disabled).toBe(true);
  expect(pinned.textContent).toContain("Run the analysis before building");
  expect(pinned.textContent).not.toContain("Settings changed");
});

test("floor areas read as a share of what FAR permits until FAR or m² is chosen; the choice is the viewer's, kept in this browser", async () => {
  const service = await openDevelop();
  await openStep("Floor area");
  const unitButtons = () => [...panel().querySelectorAll<HTMLButtonElement>(".develop-units button")];
  expect(unitButtons().map((button) => [button.textContent, button.getAttribute("aria-pressed")]))
    .toEqual([["% of FAR", "true"], ["FAR", "false"], ["m²", "false"]]);
  await act(async () => unitButtons()[1].click());
  expect(tableRows().map((row) => row[1])).toEqual(["2.2", "3", "2.2", "2.2"]);
  expect(panel().querySelector(".develop-meter-figures")!.textContent!.replace(/\s/g, " ")).toBe("MassingFAR 2.2of 2.2 permittedFAR reached");
  await act(async () => unitButtons()[2].click());
  expect(tableRows().map((row) => row[1])).toEqual(["880", "1 200", "880", "880"]);
  expect(panel().querySelector(".develop-results-table thead th:nth-child(2)")!.textContent).toBe("GFAm²");
  expect(window.localStorage.getItem("usc.develop.unit")).toBe("m2");
  expect(service.savedValues.some((values) => "unit" in values)).toBe(false);             // not a setting of the project
});

test("while the massing shown no longer matches the settings, a line above the button says to build it again", async () => {
  await openDevelop({ ...BUILT, massing: "out_of_date" });
  expect(container().querySelector(".develop-rebuild")!.textContent).toBe("The settings changed. Build the massing again.");
});

test("an out-of-date massing is drawn dimmed, the room, the received floors and the cut by the envelope with it, under the stamp", async () => {
  await openDevelop({ ...BUILT, massing: "out_of_date" }, (service) => {
    service.platesFile = { ...PLATES, development: { ...PLATES.development, floor_area_target: 1800, binding: "envelope",
                                                     envelope_cut: { floor_area_m2: 920, still_short_m2: 0 }, room_floor_area_m2: 320 } };
    service.outsideOnDisk = true;
    service.roomOnDisk = true;
  });
  expect(FakeViewerScene.latest!.layersWithObjects()).toEqual(expect.arrayContaining(["massing_outside", "massing_room"]));
  expect(dimmedLayers()).toEqual(expect.arrayContaining(["building_massing", "massing_outside", "massing_room", "massing_received"]));
  expect(container().querySelector(".viewer-out-of-date")).not.toBeNull();
});

test("a build leaves the open step open, so a floor setting can be changed and built again", async () => {
  await openDevelop();
  expect(stepHeader("Massing").getAttribute("aria-expanded")).toBe("true");
  await act(async () => buttonIn(panel(), "Build massing").click());
  await settle();
  FakeWebSocket.opened[0].send({ type: "run_finished", stages: ["massing"], files: [] });
  await settle();
  expect(stepHeader("Massing").getAttribute("aria-expanded")).toBe("true");
  expect(panel().querySelector('[data-setting="min_plate_dimension"]')).not.toBeNull();
});

test("a site the rules leave without floors is said on Floor area, closed or open, until the settings change", async () => {
  const emptied = (service: FakeService) => {
    service.platesFile = { ...PLATES, development: { ...PLATES.development, binding: "coverage", empty_sites: ["Site 2"], by_allocation: [] } };
  };
  const said = "Site 2 has no floor area, because the other sites already use all the site coverage that the rules permit.";
  await openDevelop(BUILT, emptied);
  expect(stepHeader("Floor area").querySelector(".step-summary-error")!.textContent).toContain(said);
  await openStep("Floor area");
  expect(text().split(said)).toHaveLength(2);                              // once
});

test("a current massing is drawn at full strength", async () => {
  await openDevelop(BUILT, (service) => { service.outsideOnDisk = true; });
  expect(dimmedLayers()).toEqual([]);
});

test("a current massing has no such line", async () => {
  await openDevelop();
  expect(container().querySelector(".develop-rebuild")).toBeNull();
});

const tableRows = () => [...panel().querySelectorAll(".develop-results-table tbody tr")].map((row) =>
  [...row.children].map((cell) => cell.textContent!.replace(/\s/g, " ")));

test("a built massing shows a status line, one table of its figures and its storeys, and the view draws it; its files are in Outputs", async () => {
  await openDevelop();
  expect(panel().querySelector("details")).toBeNull();                    // Massing is open: its settings, no fold and no figures
  expect(panel().querySelector(".develop-results-table")).toBeNull();
  expect(stepHeader("Floor area").textContent!.replace(/\s/g, " ")).toContain("880 of 880 m² permitted by FAR");
  await openStep("Floor area");
  const meter = panel().querySelector(".develop-meter")!;                 // the floor area against FAR, drawn
  expect(meter.querySelector(".develop-meter-figures")!.textContent!.replace(/\s/g, " ")).toBe("Massing100 %of permittedFAR reached");
  expect(meter.querySelector(".develop-meter-under")).toBeNull();
  expect(meter.querySelector(".develop-meter-mark-label")!.textContent).toBe("Permitted");      // the mark on the bar, named
  expect([...meter.querySelectorAll(".develop-bar-part")].map((part) => part.className)).toEqual(["develop-bar-part develop-bar-form"]);
  expect([...panel().querySelectorAll(".develop-results-table thead th")].map((cell) => cell.textContent))
    .toEqual(["", "GFAas % of FAR", "Footprintm²% of site", "Storeys", "Heightm"]);     // the unit under each name
  expect(tableRows()).toEqual([
    ["Permitted by planning limits", "100 %", "30075 %", "–", "–"],
    ["Maximum in the envelope", "136 %", "600", "3", "–"],
    ["Within planning limits", "100 %", "500125 %", "2", "8"],
    ["Massing", "100 %", "500125 %", "2", "8"],
  ]);                                                                       // the extra, the cut and the received are the meter's
  expect(panel().querySelector(".develop-results-table tbody tr:nth-child(2) td")!.getAttribute("title")!.replace(/\s/g, " "))
    .toBe("1 200 m², FAR 3, 136 % of FAR");
  const storeys = panel().querySelector<HTMLDetailsElement>("details.develop-storeys")!;
  expect(storeys.open).toBe(false);                                       // a section of the storeys, the top first, folded until opened
  expect(storeys.querySelector(".develop-storey-head")!.textContent).toBe("StoreyGFA as % of FAR");
  expect([...storeys.querySelectorAll(".develop-chart-row")].map((row) =>
    [row.querySelector(".develop-chart-label")!.textContent, row.querySelector(".develop-chart-figure")!.textContent])).toEqual([["2", "43 %"], ["1", "57 %"]]);
  expect(panel().querySelector(".download-list")).toBeNull();
  expect(FakeViewerScene.latest!.layersWithObjects()).toContain("building_massing");
});

test("with drawn sites the plot area is their area, said and not asked", async () => {
  await openDevelop(BUILT, (service) => {
    service.siteSource = "sites";
    service.sites = [{ name: "Site 1", points: [[0, 0, 0], [20, 0, 0], [20, 30, 0], [0, 30, 0]], height: 20, base_height: null, holes: [], original: null }];
  });
  await openStep("Rules");
  expect(text()).toContain("Site area: 600 m², from the drawn sites");
  expect([...panel().querySelectorAll("label")].some((label) => label.textContent?.startsWith("Site area"))).toBe(false);
  expect(text()).not.toContain("The maximum volume covers");
});

test("FAR, coverage and height limit are plain number fields, and each step's summary says its values", async () => {
  await openDevelop(CARVED, () => {}, { floor_area_ratio: 2.5, site_coverage: 0.6 });
  for (const name of ["floor_area_ratio", "site_coverage", "height_limit"]) {
    expect(panel().querySelector(`[data-setting="${name}"] input[type="range"]`), name).toBeNull();
    expect(panel().querySelector(`[data-setting="${name}"] input[inputmode]`), name).not.toBeNull();
  }
  await openStep("Floor area");
  expect(stepHeader("Rules").textContent).toContain("FAR 2.5, coverage 60 %, no height limit");
  expect(stepHeader("Rules").textContent).not.toContain("between");      // the form is the massing's, not a rule
  expect(stepHeader("Massing").textContent).toMatch(/.* m module, ground floor .* m, upper floors .* m/);
});

const TWO_SITES = [
  { name: "Site 1", points: [[0, 0, 0], [20, 0, 0], [20, 30, 0], [0, 30, 0]], height: 20, base_height: null, holes: [], original: null },
  { name: "Site 2", points: [[40, 0, 0], [50, 0, 0], [50, 10, 0], [40, 10, 0]], height: 20, base_height: null, holes: [], original: null },
];
const withTwoSites = (service: FakeService) => { service.siteSource = "sites"; service.sites = TWO_SITES; };
/** The choices of the Rules step's switches, each with whether it is on. */
const ruleSwitches = () => [...panel().querySelectorAll(".develop-site-rules .setting-segmented")].map((group) =>
  [...group.querySelectorAll("button")].map((button) => `${button.textContent}${button.getAttribute("aria-pressed") === "true" ? " (on)" : ""}`));
const saved = async (service: FakeService) => { await waitForTheSave(); await settle(); return service.savedValues.at(-1)!; };
const chooseRules = (name: string) => act(async () => buttonIn(panel().querySelector<HTMLElement>(".develop-site-rules")!, name).click());
const siteRows = () => [...panel().querySelectorAll(".develop-site-rules-table tbody tr")];

test("one set of rules for all drawn sites applies to the sites as a whole or to each site on its own", async () => {
  const service = await openDevelop(CARVED, withTwoSites, { floor_area_ratio: 2, site_coverage: 0.5 });
  expect(ruleSwitches()).toEqual([["All sites (on)", "Per site"], ["The sites as a whole (on)", "Each site on its own"]]);
  expect(text()).toContain("Site area: 700 m², from the drawn sites");
  await chooseRules("Each site on its own");
  const values = await saved(service);
  expect(values).toMatchObject({ rules_per_site: true });
  expect(values.site_rules ?? null).toBeNull();                                          // no site has rules of its own
  expect(ruleSwitches()).toEqual([["All sites (on)", "Per site"], ["The sites as a whole", "Each site on its own (on)"]]);
  expect(text()).toContain("Each site keeps to the rules on its own area (700 m² in total)");
  expect(panel().querySelector('[data-setting="floor_area_ratio"]')).not.toBeNull();     // the shared fields stay
  expect(siteRows()).toHaveLength(0);
  expect(stepHeader("Rules").textContent).not.toContain("on each site");                 // the open step has no summary
  await openStep("Massing");
  expect(stepHeader("Rules").textContent).toContain("FAR 2, coverage 50 %, no height limit, on each site");
  await openStep("Rules");
  await chooseRules("The sites as a whole");
  expect(await saved(service)).toMatchObject({ rules_per_site: false });
});

test("per site, each site starts from the shared rules and has its own row; its table comes back after the shared rules replaced it", async () => {
  const service = await openDevelop(CARVED, withTwoSites, { floor_area_ratio: 2, site_coverage: 0.5 });
  await chooseRules("Per site");
  expect(await saved(service)).toMatchObject({
    rules_per_site: true,
    site_rules: { "Site 1": { floor_area_ratio: 2, site_coverage: 0.5, height_limit: null },
                  "Site 2": { floor_area_ratio: 2, site_coverage: 0.5, height_limit: null } },
  });
  expect(ruleSwitches()).toEqual([["All sites", "Per site (on)"]]);
  expect(panel().querySelector('[data-setting="floor_area_ratio"]')).toBeNull();         // the shared fields give way to the rows
  expect(siteRows().map((row) => row.querySelector("th")!.textContent!.replace(/\s/g, " "))).toEqual(["Site 1600 m²", "Site 2100 m²"]);
  const coverage = siteRows()[1].querySelectorAll<HTMLInputElement>("input")[1];
  expect(coverage.value).toBe("50");
  typeAndLeave(coverage, "80");
  expect(await saved(service)).toMatchObject({ site_rules: { "Site 2": { floor_area_ratio: 2, site_coverage: 0.8, height_limit: null } } });
  await chooseRules("All sites");
  expect(await saved(service)).toMatchObject({ rules_per_site: false, site_rules: { "Site 2": { site_coverage: 0.8 } } });   // kept, not used
  await chooseRules("Each site on its own");
  expect((await saved(service)).site_rules ?? null).toBeNull();
  await chooseRules("The sites as a whole");                                             // by this way too
  await saved(service);
  await chooseRules("Per site");
  expect(await saved(service)).toMatchObject({ rules_per_site: true, site_rules: { "Site 1": { site_coverage: 0.5 }, "Site 2": { site_coverage: 0.8 } } });
});

test("a shared rule on each site also reaches a site that does not receive a transfer", async () => {
  const service = await openDevelop(CARVED, withTwoSites, { floor_area_ratio: 2, rules_per_site: true, transfer_shortfall: true });
  await openStep("Massing");
  await act(async () => panel().querySelectorAll<HTMLInputElement>(".develop-receives input")[1].click());
  expect((await saved(service)).site_rules).toEqual({ "Site 2": { floor_area_ratio: 2, site_coverage: null, height_limit: null, receives: false } });
  await openStep("Rules");
  expect(ruleSwitches()[1]).toEqual(["The sites as a whole", "Each site on its own (on)"]);
  typeAndLeave(panel().querySelector<HTMLInputElement>('[data-setting="floor_area_ratio"] input')!, "3");
  expect(await saved(service)).toMatchObject({ floor_area_ratio: 3, site_rules: { "Site 2": { floor_area_ratio: 3, receives: false } } });
});

test("a single drawn site has nothing to choose between: the fields alone", async () => {
  await openDevelop(CARVED, (service) => { service.siteSource = "sites"; service.sites = TWO_SITES.slice(0, 1); });
  expect(ruleSwitches()).toEqual([]);
  expect(panel().querySelector('[data-setting="floor_area_ratio"]')).not.toBeNull();
});

test("with rules per site the results add a row per site: what FAR permits, what its form reaches, what the envelope cuts, the limit", async () => {
  const sites = [
    { name: "Site 1", plot_area: 600, floor_area_target: 1200, footprint_cap: null, floor_area_m2: 1190, binding: "far", counted_short_m2: 0, envelope_cut: null,
      room_floor_area_m2: 400 },
    { name: "Site 2", plot_area: 100, floor_area_target: 600, footprint_cap: null, floor_area_m2: 300, binding: "envelope", counted_short_m2: 300,
      envelope_cut: { floor_area_m2: 300, still_short_m2: 0 } },
  ];
  await openDevelop(BUILT, (service) => {
    withTwoSites(service);
    service.platesFile = { ...PLATES, development: { ...PLATES.development, sites } };
  }, { rules_per_site: true });
  await openStep("Floor area");
  const rows = [...panel().querySelectorAll(".develop-sites-table tbody tr")].map((row) =>
    [...row.children].map((cell) => cell.textContent!.replace(/\s/g, " ")));
  expect([...panel().querySelectorAll(".develop-sites-table thead th")].map((cell) => cell.textContent))
    .toEqual(["SiteFAR", "Massing%", "Unused%", "Outside the envelope%", "Limit"]);                      // each site against its own FAR, under its name
  expect(rows).toEqual([["Site 12", "99 %", "33 %", "", "FAR"], ["Site 26", "50 %", "", "50 %", "envelope"]]);
  expect([...panel().querySelectorAll(".develop-sites-table tfoot td, .develop-sites-table tfoot th")].map((cell) => cell.textContent!.replace(/\s/g, " ")))
    .toEqual(["All sites2.57", "83 %", "22 %", "17 %", ""]);
  expect(panel().querySelectorAll(".develop-site-short")).toHaveLength(1);
  expect(balanceRows()).toEqual([["Below FAR", "30017 %"], ["Unused", "40022 %"], ["Transferable", "30017 %"]]);   // m², and the share of FAR
  await openStep("Massing");
  expect(panel().querySelector(".develop-transfer-switch")!.textContent).toBe("Transfer development where the envelope allows it");  // a decision of the massing
  expect(panel().querySelector(".develop-receivers")).toBeNull();
  await openStep("Rules");
  expect(panel().querySelector(".develop-transfer")).toBeNull();
});

test("a transfer moves the shortfall onto sites with extra: which sites receive is chosen under it, the received floors a row, a column and a colour", async () => {
  const sites = [
    { name: "Site 1", plot_area: 600, floor_area_target: 1200, footprint_cap: null, floor_area_m2: 1190, binding: "far", counted_short_m2: 0, envelope_cut: null,
      room_floor_area_m2: 100, received_m2: 300 },
    { name: "Site 2", plot_area: 100, floor_area_target: 600, footprint_cap: null, floor_area_m2: 300, binding: "envelope", counted_short_m2: 300,
      envelope_cut: { floor_area_m2: 300, still_short_m2: 0 }, room_floor_area_m2: 0, received_m2: 0 },
  ];
  const service = await openDevelop(BUILT, (service) => {
    withTwoSites(service);
    service.platesFile = { ...PLATES, development: { ...PLATES.development, sites, transfer: { short_m2: 300, received_m2: 300, still_short_m2: 0 } } };
    service.receivedOnDisk = true;
  }, { rules_per_site: true, transfer_shortfall: true, site_rules: { "Site 1": { floor_area_ratio: 2 }, "Site 2": { floor_area_ratio: 6 } } });
  await openStep("Floor area");
  expect(tableRows().map((row) => row[0])).not.toContain("Received from other sites");     // the received floors are a part of the meter's bar
  expect(panel().querySelector(".develop-meter .develop-bar-received")).not.toBeNull();
  expect(panel().querySelector(".develop-meter-label")!.textContent).toBe("Massing with floors received");
  expect([...panel().querySelectorAll(".develop-sites-table tbody tr")].map((row) => row.children[3].textContent)).toEqual(["25 %", ""]);
  expect(balanceRows()).toEqual([["Below FAR", "30017 %"], ["Unused", "40022 %"], ["Received", "30017 %"]]);
  expect(FakeViewerScene.latest!.layersWithObjects()).toContain("massing_received");
  expect([...container().querySelectorAll(".viewer-massing-legend li")].map((item) => item.textContent!.replace(/\s/g, " ")))
    .toContain("Received from other sites");
  await openStep("Massing");
  expect(panel().querySelector(".develop-receivers legend")!.textContent).toBe("Receiving sites");
  const receives = [...panel().querySelectorAll<HTMLLabelElement>(".develop-receives")];
  expect(receives.map((label) => [label.textContent, label.querySelector("input")!.checked])).toEqual([["Site 1", true], ["Site 2", true]]);
  await act(async () => receives[1].querySelector("input")!.click());
  await waitForTheSave();
  await settle();
  expect(service.savedValues.at(-1)).toMatchObject({ site_rules: { "Site 2": { floor_area_ratio: 6, receives: false } } });
});

const balanceRows = () => [...panel().querySelectorAll(".develop-balance .develop-chart-row")].map((row) =>
  [row.querySelector(".develop-chart-label")!.textContent, row.querySelector(".develop-chart-figure")!.textContent!.replace(/\s/g, " ")]);

test("the five steps from vertical to spread are drawn as blocks with the same rules, their figures under them, the step built and the least short marked", async () => {
  const step = (allocation: number, floor: number, short: number, footprint: number, storeys: number) =>
    ({ allocation, floor_area_m2: floor, footprint_m2: footprint, storeys, height_m: 5 * storeys, short_m2: short, cut_m2: short });
  await openDevelop(BUILT, (service) => {
    service.platesFile = { ...PLATES, development: { ...PLATES.development,
      by_allocation: [step(0, 700, 180, 200, 4), step(0.25, 760, 120, 240, 4), step(0.5, 800, 280, 300, 3), step(0.75, 860, 20, 360, 3),
                      step(1, 840, 40, 400, 2)] } };
  });
  await openStep("Floor area");
  const fold = panel().querySelector<HTMLDetailsElement>("details.develop-steps")!;
  expect(fold.querySelector("summary")!.textContent).toBe("Vertical vs spread");
  expect([...fold.querySelectorAll(".develop-step-tags td")].map((cell) => cell.textContent)).toEqual(["", "", "", "current", "", ""]);
  expect(fold.querySelector(".develop-step-axis")!.textContent).toBe("VerticalSpread");
  const chart = fold.querySelector("table.develop-steps-chart")!;
  const row = (key: string) => [...chart.querySelectorAll(`.develop-step-${key} td`)].map((cell) => cell.textContent);
  expect([...chart.querySelectorAll("tbody th")].map((cell) => cell.textContent)).toEqual(["GFA"]);    // storeys and coverage in the tooltip
  expect(row("floor")).toEqual(["80 %", "86 %", "91 %", "98 %", "95 %"]);
  expect(chart.querySelector("button.develop-step-pick")!.getAttribute("title")!.replace(/\s/g, " ")).toContain("Storeys: 4 Coverage: 50 %");   // of the 400 m² site
  // Each block: its footprint against the widest step's, its height against the tallest's, a line between storeys
  const blocks = [...chart.querySelectorAll<HTMLElement>(".develop-step-block")];
  expect(blocks.map((block) => [block.style.width, block.style.height, block.style.getPropertyValue("--storeys")])).toEqual([
    ["50%", "100%", "4"], ["60%", "100%", "4"], ["75%", "75%", "3"], ["90%", "75%", "3"], ["100%", "50%", "2"]]);
  const picks = [...chart.querySelectorAll<HTMLButtonElement>("button.develop-step-pick")];
  expect(picks.map((pick) => [pick.getAttribute("aria-label"), pick.getAttribute("aria-pressed")])).toEqual([
    ["Most vertical", "false"], ["Vertical", "false"], ["Intermediate", "true"], ["Spread", "false"], ["Most spread", "false"]]);
  expect(chart.querySelector(".develop-step-floor td.develop-step-current")!.textContent).toBe("91 %");
  expect(chart.querySelector("td.develop-step-least")!.textContent).toBe("98 %");
});

test("the steps hold their settings without group headings or folds; Keep is a two-way switch of the massing", async () => {
  const service = await openDevelop(CARVED);
  expect(panel().querySelectorAll(".setting-group-title")).toHaveLength(0);
  expect(panel().querySelector('[data-setting="keep_side"]')).toBeNull();               // not a rule
  await openStep("Massing");
  expect(panel().querySelector('[data-setting="plate_stacking"]')).not.toBeNull();     // the less used settings are not folded
  expect(panel().querySelector(".setting-fold")).toBeNull();
  const keep = [...panel().querySelectorAll<HTMLButtonElement>('[data-setting="keep_side"] .setting-segmented button')];
  expect(keep.map((button) => [button.textContent, button.getAttribute("aria-pressed")])).toEqual([["Frontage", "true"], ["Interior", "false"]]);
  await act(async () => keep[1].click());
  await waitForTheSave();
  await settle();
  expect(service.savedValues.at(-1)).toMatchObject({ keep_side: "interior" });
});

test("a click on one of the five options saves it as vertical vs spread and builds the massing with it", async () => {
  const step = (allocation: number) => ({ allocation, floor_area_m2: 800, footprint_m2: 300, storeys: 3, height_m: 15, short_m2: 0, cut_m2: 0 });
  const service = await openDevelop(BUILT, (service) => {
    service.platesFile = { ...PLATES, development: { ...PLATES.development, by_allocation: [0, 0.25, 0.5, 0.75, 1].map(step) } };
  });
  await openStep("Floor area");
  const picks = [...panel().querySelectorAll<HTMLButtonElement>("button.develop-step-pick")];
  expect(picks[4].title).toContain("Click to build this option");
  await act(async () => picks[2].click());                                  // the option built: nothing to do
  expect(service.runsStarted).toEqual([]);
  await act(async () => picks[4].click());
  await settle();
  expect(service.savedValues.at(-1)).toMatchObject({ allocation: 1 });
  expect(service.runsStarted).toEqual([["massing"]]);
});

test("the plot area is the maximum volume's footprint, or another value typed after the switch", async () => {
  const service = await openDevelop();
  await openStep("Rules");
  const switchButtons = () => [...panel().querySelectorAll<HTMLButtonElement>('[data-setting="plot_area"] .setting-segmented button')];
  expect(switchButtons().map((button) => [button.textContent, button.getAttribute("aria-pressed")]))
    .toEqual([["Maximum volume footprint", "true"], ["Custom site area", "false"]]);
  expect(text()).toContain("600 m², the maximum volume's footprint.");
  await act(async () => switchButtons()[1].click());
  await waitForTheSave();
  await settle();
  expect(service.savedValues.at(-1)).toMatchObject({ plot_area: 600 });                 // typing starts from the footprint
  expect(panel().querySelector<HTMLInputElement>('[data-setting="plot_area"] input[inputmode]')!.value).toBe("600");
  await act(async () => switchButtons()[0].click());
  await waitForTheSave();
  await settle();
  expect(service.savedValues.at(-1)).toMatchObject({ plot_area: null });
});

test("a height limit alone that keeps the envelope's upper floors out is named as the limit, without a FAR meter", async () => {
  await openDevelop(BUILT, (service) => {
    service.platesFile = { ...PLATES, development: { ...PLATES.development, floor_area_target: null, footprint_cap: null, plot_area: null,
                                                     binding: "height_limit" } };
  }, { height_limit: 8 });
  await openStep("Floor area");
  const meter = panel().querySelector(".develop-meter")!;
  expect(meter.querySelector(".develop-meter-figures")).toBeNull();
  expect(meter.querySelector(".develop-limit-tag")!.textContent).toBe("Limited by height limit");
});

test("an empty FAR reads no limit", async () => {
  await openDevelop(CARVED);
  expect(panel().querySelector<HTMLInputElement>('[data-setting="floor_area_ratio"] input[inputmode]')!.placeholder).toBe("no limit");
});

test("emptying FAR in Develop saves it as null, so the stored FAR is cleared, not kept", async () => {
  const service = await openDevelop(CARVED, () => {}, { floor_area_ratio: 2, plot_area: 600 });
  const far = panel().querySelector<HTMLInputElement>('[data-setting="floor_area_ratio"] input[inputmode]')!;
  expect(far.value).toBe("2");
  typeAndLeave(far, "");
  await waitForTheSave();
  await settle();
  expect(service.savedValues.at(-1)).toMatchObject({ floor_area_ratio: null });
});

test("FAR beyond the envelope: the status says how much is short, the table gives the cut (red) and the extra (green), the legend names them", async () => {
  const envelope_cut = { floor_area_m2: 920, still_short_m2: 0 };
  await openDevelop(BUILT, (service) => {
    service.platesFile = { ...PLATES, development: { ...PLATES.development, floor_area_target: 1800, capacity_m2: 1200, binding: "envelope", counted_short_m2: 920, envelope_cut,
                                                     room_floor_area_m2: 320 } };
    service.outsideOnDisk = true;
    service.roomOnDisk = true;
  });
  await openStep("Floor area");
  const meter = panel().querySelector(".develop-meter")!;
  expect(meter.classList.contains("develop-meter-short")).toBe(true);
  expect(meter.querySelector(".develop-meter-under")!.textContent).toBe("Limited by the envelope");      // why it is short, not again how much
  expect([...meter.querySelectorAll(".develop-bar-part")].map((part) => part.className.replace("develop-bar-part develop-bar-", "")))
    .toEqual(["form", "outside", "room"]);                                  // up to FAR first, then the room left
  expect(tableRows().slice(4)).toEqual([]);                                // the extra and the cut are the meter's parts, not rows
  expect(panel().querySelectorAll(".develop-results-table .develop-key-swatch")).toHaveLength(1);
  expect(FakeViewerScene.latest!.layersWithObjects()).toEqual(expect.arrayContaining(["massing_outside", "massing_room"]));
  // The view's legend says what each colour is, whichever step is open
  const legend = container().querySelector(".viewer-massing-legend")!;
  expect(legend.closest("section")!.querySelector("h3")!.textContent).toBe("Massing");
  expect([...legend.querySelectorAll("li")].map((item) => item.textContent!.replace(/\s/g, " "))).toEqual([
    "Massing", "Unused in the envelope", "Permitted, outside the envelope",
  ]);
});
