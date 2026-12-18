import { expect, test } from "vitest";
import type { RunSummary } from "../api_client/client";
import type { StudyCard } from "../simulate/study_card";
import { formatNumber } from "../format_numbers";
import { messages } from "../messages";
import { settingView } from "../settings_form/presentation";
import { escapeCell, projectReport, type ProjectReportInput, type ReportCriterion, type ReportStudy } from "./project_report";

const NOTHING = { preprocessing: "missing", thresholding: "missing", exporting: "missing", massing: "missing" } as const;
const BUILT = { preprocessing: "current", thresholding: "current", exporting: "current", massing: "missing" } as const;
const ROOFS: ReportCriterion = { name: "Solar energy on roofs", on: true, mode: "Solar energy", protects: ["roofs", "windows"],
                                 settingsLine: "1 Jan to 31 Dec", ruleLine: "Carve amount 70 %", resultLine: "Keeps 66 % of the volume", outOfDate: false };
const FACADES: ReportCriterion = { ...ROOFS, name: "Sun hours on facades", mode: "Sun hours", on: false, resultLine: null };
const SUMMARY = {
  carving: null, envelope: { mesh_file: "export.ply", envelope_volume_m3: 4199 }, massing: null, criteria: [],
  chain: { volume_after_each_m3: [4199], share_of_max_volume_kept: 0.662, max_volume_m3: 6338 },
} as RunSummary;
const base: ProjectReportInput = {
  projectName: "p", written: new Date(2026, 11, 17, 15, 30), version: "0.12.3", runInProgress: false, stages: NOTHING, summary: null,
  location: { latitude: 40.6, longitude: 22.9, weatherFile: "weather.epw", weatherPlace: "Thessaloniki" }, north: 0,
  site: { maxVolumeFiles: ["max_volume.ply"], drawnSites: null, contextFiles: ["neighbors.ply"], testSurfaceFiles: ["roofs", "windows"] },
  criteria: [], develop: null, studies: [], runReport: null,
};
const CARD: StudyCard = {
  unit: "kWh/m²", sunDayStep: 1, maxVolumeKeptShare: 0.4,
  surroundings: { mean: 700, lowestTenth: 120, shareAtTarget: null, keptShare: 0.8 }, building: null,
};

test("a project with nothing built: the project part, and each result part says it is not built yet; no engine words", () => {
  const report = projectReport(base);
  expect(report).toMatch(/^# p report\n/);
  expect(report).toContain("## Project");
  expect(report).toContain("Thessaloniki");
  expect(report).toContain("max_volume.ply");
  expect(report).toMatch(/## Results\n\nThe envelope and the massing are not built yet\./);
  for (const word of ["voxel", "ray", "C:\\", "Grid"]) expect(report).not.toContain(word);
});

test("the criteria in a table, a switched-off one apart; the envelope's volume and share of the maximum volume", () => {
  const report = projectReport({ ...base, stages: BUILT, summary: SUMMARY, criteria: [ROOFS, FACADES] });
  expect(report).toContain("| Criterion | Mode | Protects | Period and settings | Carving rule | Result |");
  expect(report).toContain("| Solar energy on roofs | Solar energy | roofs and windows | 1 Jan to 31 Dec | Carve amount 70 % | Keeps 66 % of the volume |");
  expect(report).toContain("Switched off, not used: Sun hours on facades (Sun hours).");
  expect(report).toContain(formatNumber(4199, "m³"));
  expect(report).toContain(formatNumber(6338, "m³"));
  expect(report).toContain("66\u00a0%");
});

test("a part out of date is kept and marked", () => {
  const report = projectReport({ ...base, stages: { ...BUILT, exporting: "out_of_date" }, summary: SUMMARY, criteria: [ROOFS] });
  expect(report).toMatch(/## Results\n\nOut of date: the settings changed after this was computed\.\n/);
  expect(report).toContain(formatNumber(4199, "m³"));
});

test("the envelope's share is of its own volume, not the carving's since: an envelope out of date keeps its own figures together", () => {
  const carvedSince = { ...SUMMARY, chain: { ...SUMMARY.chain!, share_of_max_volume_kept: 0.32 } } as RunSummary;
  const report = projectReport({ ...base, stages: { ...BUILT, exporting: "out_of_date" }, summary: carvedSince, criteria: [ROOFS] });
  expect(report).toContain(`Envelope: ${formatNumber(4199, "m³")}, 66\u00a0% of the maximum volume`);
});

test("a study's figures in a table, and one with no result", () => {
  const studies: ReportStudy[] = [
    { name: "Solar energy on the neighbours", measures: "Solar energy", state: "current", stand: "envelope", card: CARD },
    { name: "Daylight", measures: "Daylight", state: "not_run", stand: "max_volume", card: null },
  ];
  const report = projectReport({ ...base, stages: BUILT, summary: SUMMARY, studies });
  expect(report).toContain("### Solar energy on the neighbours");
  expect(report).toContain("| Study surfaces, with the envelope built | 700\u00a0kWh/m² | 120\u00a0kWh/m² | 80\u00a0% (maximum volume: 40\u00a0%) | – |");
  expect(report).toMatch(/### Daylight\n\nMetric: Daylight\.\n\nNo result yet\./);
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
  expect(report).toMatch(/### S\n\nMetric: Solar energy \(kWh\/m²\)\.\n\nNo result yet\./);
});

test("the massing's floors are the panels' count; a quick sun hours study says so; no version leaves the clause out", () => {
  const summary = { ...SUMMARY, massing: { export_mesh_file: "m.ply", floor_area_m2_per_storey: [185, 0, 185], total_floor_area_m2: 370 } } as RunSummary;
  const quick: StudyCard = { ...CARD, sunDayStep: 7 };
  const report = projectReport({ ...base, version: "", stages: { ...BUILT, massing: "current" }, summary, massingFloors: 3,
                                 studies: [{ name: "Quick", measures: "Sun hours", state: "current", stand: "envelope", card: quick }] });
  expect(report).toContain("Massing: 3 storeys");
  expect(report).toContain(messages.resultQuick(7));
  expect(report).toMatch(/^# p report\n\n17 Dec 2026, 15:30\n/);
  expect(projectReport(base)).toMatch(/^# p report\n\nUrban Solar Carver 0\.12\.3, 17 Dec 2026, 15:30\n/);
});

test("table cells escape marks and a closing backslash; the surroundings row and the drawn sites with their heights", () => {
  expect(escapeCell("A*1*\\")).toBe("A\\*1\\*\\\\");
  const report = projectReport({ ...base, surroundingsBlock: true, sharedSettings: [["Voxel size", "1 m"]],
    site: { ...base.site, maxVolumeFiles: [], drawnSites: [{ name: "Plot A", height: 21 }, { name: "B", height: 9.5 }] } });
  expect(report).toContain(`| ${settingView("context_blocks_rays", "").label} | yes |`);
  expect(report).toContain("Sites: Plot A (max height 21\u00a0m), B (max height 9.5\u00a0m)");
  expect(projectReport({ ...base, surroundingsBlock: true, site: { ...base.site, contextFiles: [] } })).not.toContain(settingView("context_blocks_rays", "").label);
});

const RUN_REPORT = `# UrbanSolarCarver run report

*Generated 2026-12-17 15:34:21*

## Configuration

| Parameter | Value |
|-----------|-------|
| Voxel size | 1.0 m |
| EPW | C:\\Users\\a\\projects\\New building among neighbors\\inputs\\weather.epw |

### Context and terrain

- **Used:** context

## Export

- **Output mesh:** \`/home/a/my projects/p/run/exporting/export.ply\`
- **Voxels kept / removed:** 4,199 / 2,139
- **Bounding box:** 18.0 × 18.0 × 22.0 m
`;

test("one report: the run's figures close it under Technical details, without the run report's own title, date line or folders", () => {
  const report = projectReport({ ...base, stages: BUILT, summary: SUMMARY, runReport: RUN_REPORT });
  expect(report).toMatch(/## Technical details\n\nFigures from the last run, 17 Dec 2026, 15:34\.\n\n### Settings\n/);
  expect(report).toContain("**Context and terrain**");        // the preview reads three levels of heading below the title
  expect(report).not.toContain("####");
  expect(report).toContain("- **Voxels kept / removed:** 4,199 / 2,139");
  expect(report).toContain("| Weather file | weather.epw |");
  expect(report).toContain("- **Output mesh:** `export.ply`");
  expect(report).toContain("18.0 × 18.0 × 22.0 m");
  expect(report).not.toMatch(/run report|Generated|Users|home\/a/);
  expect(report.trimEnd().endsWith("- **Bounding box:** 18.0 × 18.0 × 22.0 m")).toBe(true);
  // Out of date figures say so; no run, no section
  expect(projectReport({ ...base, stages: { ...BUILT, exporting: "out_of_date" }, summary: SUMMARY, runReport: RUN_REPORT }))
    .toMatch(/## Technical details\n\nFigures from the last run, 17 Dec 2026, 15:34\. Out of date: the settings changed after this was computed\./);
  expect(projectReport({ ...base, runReport: null })).not.toContain("Technical details");
});

test("the run's figures in the app's names; in a run of several criteria the sections of the last one say so", () => {
  const chain = `# UrbanSolarCarver run report

*Generated 2026-12-17 15:34:21*

## Criteria

Each criterion decides among the voxels the one before it kept. The Configuration, Preprocessing and Thresholding sections describe the last criterion.

## Configuration

| Parameter | Value |
|-----------|-------|
| EPW | weather.epw |

## Preprocessing

- **Time:** 3.9s

## Thresholding

- **Threshold value:** 887.7
`;
  const report = projectReport({ ...base, stages: BUILT, summary: SUMMARY, runReport: chain });
  expect(report).toContain(messages.report.chainNote);
  expect(report).toContain("### Settings of the last criterion\n\n| Setting | Value |\n|-----------|-------|\n| Weather file | weather.epw |");
  expect(report).toContain("### Analysis of the last criterion");
  expect(report).toContain("### Carving of the last criterion\n\n- **Cutoff:** 887.7");
  expect(projectReport({ ...base, stages: BUILT, summary: SUMMARY, runReport: RUN_REPORT })).toContain("### Settings\n");
});

test("a run report that has the app's names already is shown as it is, with its date", () => {
  const chain = `# Urban Solar Carver run report

*Generated 18 Dec 2026, 09:35*

## Criteria

## Settings of the last criterion

| Setting | Value |
|-----------|-------|
| Weather file | weather.epw |

## Carving of the last criterion

- **Cutoff:** 887.7
`;
  const report = projectReport({ ...base, stages: BUILT, summary: SUMMARY, runReport: chain });
  expect(report).toContain("Figures from the last run, 18 Dec 2026, 09:35.");
  expect(report).not.toMatch(/run report|Generated/);
  expect(report).toContain("### Settings of the last criterion\n\n| Setting | Value |\n|-----------|-------|\n| Weather file | weather.epw |");
  expect(report.trimEnd().endsWith("### Carving of the last criterion\n\n- **Cutoff:** 887.7")).toBe(true);
});
