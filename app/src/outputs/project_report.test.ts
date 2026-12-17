import { expect, test } from "vitest";
import type { RunSummary } from "../api_client/client";
import type { StudyCard } from "../simulate/study_card";
import { formatNumber } from "../format_numbers";
import { messages } from "../messages";
import { escapeCell, projectReport, type ProjectReportInput, type ReportCriterion, type ReportStudy } from "./project_report";

const NOTHING = { preprocessing: "missing", thresholding: "missing", exporting: "missing", massing: "missing" } as const;
const BUILT = { preprocessing: "current", thresholding: "current", exporting: "current", massing: "missing" } as const;
const ROOFS: ReportCriterion = { name: "Solar energy on roofs", on: true, mode: "Solar energy", protects: ["roofs", "windows"],
                                 settingsLine: "1 Jan to 31 Dec", ruleLine: "Carve 70 %", resultLine: "66 % of the volume kept", outOfDate: false };
const FACADES: ReportCriterion = { ...ROOFS, name: "Sun hours on facades", mode: "Sun hours", on: false, resultLine: null };
const SUMMARY = {
  carving: null, envelope: { mesh_file: "export.ply", envelope_volume_m3: 4199 }, massing: null, criteria: [],
  chain: { volume_after_each_m3: [4199], share_of_max_volume_kept: 0.662, max_volume_m3: 6338 },
} as RunSummary;
const base: ProjectReportInput = {
  projectName: "p", written: new Date(2026, 11, 17, 15, 30), version: "0.12.3", runInProgress: false, stages: NOTHING, summary: null,
  location: { latitude: 40.6, longitude: 22.9, weatherFile: "weather.epw", weatherPlace: "Thessaloniki" }, north: 0,
  site: { maxVolumeFiles: ["max_volume.ply"], drawnSites: null, contextFiles: ["neighbors.ply"], testSurfaceFiles: ["roofs", "windows"] },
  criteria: [], develop: null, studies: [], hasRunReport: false,
};
const CARD: StudyCard = {
  unit: "kWh/m²", sunDayStep: 1, maxVolumeKeptShare: 0.4,
  surroundings: { mean: 700, lowestTenth: 120, shareAtTarget: null, keptShare: 0.8 }, building: null,
};

test("a project with nothing built: the project part, and each result part says it is not built yet; no engine words", () => {
  const report = projectReport(base);
  expect(report).toMatch(/^# p report\n/);
  expect(report).toContain("## The project");
  expect(report).toContain("Thessaloniki");
  expect(report).toContain("max_volume.ply");
  expect(report).toMatch(/## What came out\n\nNot built yet\./);
  for (const word of ["voxel", "ray", "C:\\", "Grid"]) expect(report).not.toContain(word);
});

test("the criteria in plain words, a switched-off one apart; the envelope's volume and share of the maximum volume", () => {
  const report = projectReport({ ...base, stages: BUILT, summary: SUMMARY, criteria: [ROOFS, FACADES] });
  expect(report).toContain("1. **Solar energy on roofs**: Solar energy, protecting roofs and windows, 1 Jan to 31 Dec, Carve 70 %. 66 % of the volume kept.");
  expect(report).toMatch(/Switched off: \*\*Sun hours on facades\*\* \(Sun hours\)/);
  expect(report).toContain(formatNumber(4199, "m³"));
  expect(report).toContain(formatNumber(6338, "m³"));
  expect(report).toContain("66\u00a0%");
});

test("a part out of date is kept and marked", () => {
  const report = projectReport({ ...base, stages: { ...BUILT, exporting: "out_of_date" }, summary: SUMMARY, criteria: [ROOFS] });
  expect(report).toMatch(/## What came out\n\nOut of date: run again to update\.\n/);
  expect(report).toContain(formatNumber(4199, "m³"));
});

test("the envelope's share is of its own volume, not the carving's since: an envelope out of date keeps its own figures together", () => {
  const carvedSince = { ...SUMMARY, chain: { ...SUMMARY.chain!, share_of_max_volume_kept: 0.32 } } as RunSummary;
  const report = projectReport({ ...base, stages: { ...BUILT, exporting: "out_of_date" }, summary: carvedSince, criteria: [ROOFS] });
  expect(report).toContain(`Envelope: ${formatNumber(4199, "m³")}, 66\u00a0% of the maximum volume`);
});

test("a study with its figures, one with no result, and the run report pointed to", () => {
  const studies: ReportStudy[] = [
    { name: "Solar energy on the neighbours", measures: "Solar energy", state: "current", stand: "envelope", card: CARD },
    { name: "Daylight", measures: "Daylight", state: "not_run", stand: "max_volume", card: null },
  ];
  const report = projectReport({ ...base, stages: BUILT, summary: SUMMARY, studies, hasRunReport: true });
  expect(report).toContain("### Solar energy on the neighbours");
  expect(report).toContain("With the envelope standing: keeps 80\u00a0% of the no-build value");
  expect(report).toContain("the maximum volume would keep 40\u00a0%");
  expect(report).toMatch(/### Daylight\n\nMeasures Daylight\.\n\nNo result yet\./);
  expect(report).toContain("run_report.md");
});

test("a run in progress is said under the title", () => {
  expect(projectReport({ ...base, runInProgress: true })).toMatch(/^# p report\n\n.*\n\nA run is in progress/);
});

test("table cells escape the bar and line breaks", () => {
  expect(escapeCell("a|b\nc")).toBe("a\\|b c");
});

test("no Development part while the massing is not built, though its figures are still held", () => {
  const develop = { unit: "m2", units: ["m2"], meter: null, limit: null, notes: [], sites: null, steps: null, storeys: null,
                    rows: [{ kind: "form", label: "Buildable form", floorArea: "924", footprint: "184", storeys: "5", height: "17" }] } as never;
  expect(projectReport({ ...base, stages: BUILT, summary: SUMMARY, develop })).not.toContain("## Development");
  expect(projectReport({ ...base, stages: { ...BUILT, massing: "current" }, summary: SUMMARY, develop })).toContain("## Development");
});

test("a block of a study's card without points (a NaN mean) is left out, as the card leaves it out", () => {
  const empty: StudyCard = { ...CARD, surroundings: { mean: Number.NaN, lowestTenth: Number.NaN, shareAtTarget: null, keptShare: null } };
  const report = projectReport({ ...base, stages: BUILT, summary: SUMMARY,
                                 studies: [{ name: "S", measures: "Solar energy", state: "current", stand: "envelope", card: empty }] });
  expect(report).not.toContain("NaN");
  expect(report).toMatch(/### S\n\nMeasures Solar energy \(kWh\/m²\)\.\n\nNo result yet\./);
});

test("the massing's floors are the panels' count; a quick sun hours study says so; no version leaves the clause out", () => {
  const summary = { ...SUMMARY, massing: { export_mesh_file: "m.ply", floor_area_m2_per_storey: [185, 0, 185], total_floor_area_m2: 370 } } as RunSummary;
  const quick: StudyCard = { ...CARD, sunDayStep: 7 };
  const report = projectReport({ ...base, version: "", stages: { ...BUILT, massing: "current" }, summary, massingFloors: 3,
                                 studies: [{ name: "Quick", measures: "Sun hours", state: "current", stand: "envelope", card: quick }] });
  expect(report).toContain("Massing: 3 floors");
  expect(report).toContain(messages.resultQuick(7));
  expect(report).toMatch(/^# p report\n\nWritten 17 Dec 2026, 15:30\.\n/);
});

test("table cells escape marks and a closing backslash; the surroundings row and the drawn sites with their heights", () => {
  expect(escapeCell("A*1*\\")).toBe("A\\*1\\*\\\\");
  const report = projectReport({ ...base, surroundingsBlock: true, sharedSettings: [["Resolution of the volume", "1 m"]],
    site: { ...base.site, maxVolumeFiles: [], drawnSites: [{ name: "Plot A", height: 21 }, { name: "B", height: 9.5 }] } });
  expect(report).toContain("| Surroundings block sun and sky | yes |");
  expect(report).toContain("Site: 2 drawn sites: Plot A (21\u00a0m) and B (9.5\u00a0m)");
  expect(projectReport({ ...base, surroundingsBlock: true, site: { ...base.site, contextFiles: [] } })).not.toContain("Surroundings block");
});
