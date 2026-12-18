// The project report: a Markdown document of what was asked, what was run with which settings and what came out, written from the
// figures the panels show (the run summary, the Develop figures, the studies' result cards), for experts and decision makers alike.
// No engine words (voxels, rays, timings, paths): those are in the run report, which the last part points to. A part whose result
// is out of date is kept and marked. Text only for now; pictures of the 3D view come with snapshots (reporting design, 2026-12-17).
import type { RunSummary } from "../api_client/client";
import type { DevelopReport } from "../develop/develop_figures";
import { formatNumber, formatPercent, formattedNumber, withUnit } from "../format_numbers";
import { messages } from "../messages";
import { settingView } from "../settings_form/presentation";
import type { StudyCard } from "../simulate/study_card";
import type { PipelineStage, StageState } from "../stages";
import type { StudyStand, StudyStatistics } from "../viewer/study_values";

/** A criterion as its card words it: its name, mode, what it protects, its period or angle, its carving rule and its result. */
export interface ReportCriterion {
  name: string;
  on: boolean;
  mode: string;
  protects: string[];
  /** The period ("21 Dec, 7 to 19 h") or the angle; null when the criterion has neither. */
  settingsLine: string | null;
  ruleLine: string;
  /** "66 % of the volume kept"; null before it has run. */
  resultLine: string | null;
  outOfDate: boolean;
}

export interface ReportStudy {
  name: string;
  /** What the study measures, by its metric's label ("Solar energy"). */
  measures: string;
  state: "current" | "out_of_date" | "not_run" | "refused";
  stand: StudyStand;
  /** Its result card; null without a result, or when its values could not be read. */
  card: StudyCard | null;
}

export interface ProjectReportInput {
  projectName: string;
  written: Date;
  version: string;
  runInProgress: boolean;
  stages: Record<PipelineStage, StageState>;
  summary: RunSummary | null;
  /** The site's latitude and longitude (null when not set), and the weather file with the place it names. */
  location: { latitude: number | null; longitude: number | null; weatherFile: string | null; weatherPlace: string | null };
  north: number;
  /** The site: the maximum volume's files, or the drawn sites with each one's max height (null for a mesh maximum volume). */
  site: { maxVolumeFiles: string[]; drawnSites: { name: string; height: number }[] | null; contextFiles: string[]; testSurfaceFiles: string[] };
  /** Whether the surroundings block sun and sky (the project settings' switch); null when not known. Shown only with surroundings. */
  surroundingsBlock?: boolean | null;
  /** The massing's floors as the panels count them (its plates); absent: the storeys with floor area. */
  massingFloors?: number | null;
  /** The settings every criterion shares, as rows of label and value; none leaves the table out. */
  sharedSettings?: [string, string][];
  criteria: ReportCriterion[];
  develop: DevelopReport | null;
  studies: ReportStudy[];
  /** The engine's report of the last run (run_report.md), closing the report as its technical details; null: none. */
  runReport: string | null;
}

const text = messages.report;

/** A table cell: a bar would end the cell, a line break the row, a closing backslash the bar after it; marks would be read. */
export function escapeCell(value: string): string {
  return value.replace(/([\\*`[\]|])/g, "\\$1").replace(/\r?\n/g, " ");
}

/** A name in running text, not read as Markdown marks. */
const plain = (value: string) => value.replace(/([\\*`[\]])/g, "\\$1");

const listed = (items: string[]) =>
  items.length <= 1 ? (items[0] ?? "") : `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;

const table = (head: string[], rows: string[][]) =>
  [`| ${head.map(escapeCell).join(" | ")} |`, `|${head.map(() => " --- ").join("|")}|`,
   ...rows.map((row) => `| ${row.map(escapeCell).join(" | ")} |`)].join("\n");

const cubic = (value: number) => formatNumber(value, "m³");

function dateText(date: Date): string {
  const two = (value: number) => String(value).padStart(2, "0");
  return `${date.getDate()} ${text.months[date.getMonth()]} ${date.getFullYear()}, ${two(date.getHours())}:${two(date.getMinutes())}`;
}

function projectPart(input: ProjectReportInput): string[] {
  const { location, site } = input;
  const degrees = (value: number) => formattedNumber(Math.abs(value));
  const maxVolume = input.summary?.chain?.max_volume_m3 == null ? null : cubic(input.summary.chain.max_volume_m3);
  const drawn = site.drawnSites !== null && site.drawnSites.length > 0 ? site.drawnSites : null;
  const lines = [
    location.latitude === null || location.longitude === null ? text.noLocation
      : text.location(messages.locationSummaryCoordinates(degrees(location.latitude), location.latitude >= 0, degrees(location.longitude), location.longitude >= 0)),
    location.weatherFile === null ? text.noWeatherFile : text.weatherFile(location.weatherFile, location.weatherPlace),
    ...(input.north === 0 ? [] : [text.north(withUnit(formattedNumber(input.north), "°"))]),
    ...(drawn !== null
      ? [text.drawnSites(drawn.map((each) => text.siteHeight(each.name, withUnit(formattedNumber(each.height), messages.units.metres))).join(", ")),
         ...(maxVolume === null ? [] : [text.maxVolume(maxVolume)])]
      : [site.maxVolumeFiles.length > 0 ? text.maxVolumeFile(listed(site.maxVolumeFiles), maxVolume)
        : maxVolume === null ? text.noSite : text.maxVolume(maxVolume)]),
    text.context(site.contextFiles.length === 0 ? text.none : listed(site.contextFiles)),
    text.testSurfaces(site.testSurfaceFiles.length === 0 ? text.none : listed(site.testSurfaceFiles)),
  ];
  return [`## ${text.projectHeading}`, lines.map((line) => `- ${plain(line)}`).join("\n")];
}

function criteriaPart(input: ProjectReportInput): string[] {
  const on = input.criteria.filter((criterion) => criterion.on);
  const off = input.criteria.filter((criterion) => !criterion.on);
  const rows = on.map((criterion) => {
    const result = criterion.resultLine ?? "";
    return [criterion.name, criterion.mode, criterion.protects.length === 0 ? text.none : listed(criterion.protects),
            criterion.settingsLine ?? text.defaults, criterion.ruleLine, criterion.outOfDate && result !== "" ? text.outOfDateCell(result) : result];
  });
  const surroundings = input.surroundingsBlock ?? null;
  const shared = [...(input.sharedSettings ?? []),
    ...(surroundings === null || input.site.contextFiles.length === 0 ? [] : [[settingView("context_blocks_rays", "").label, surroundings ? text.yes : text.no] as [string, string]])];
  return [
    `## ${text.criteriaHeading}`,
    ...(input.criteria.length === 0 ? [text.noCriteria] : []),
    ...(rows.length === 0 ? [] : [table(text.criteriaColumns, rows)]),
    ...(off.length === 0 ? [] : [text.switchedOff(off.map((criterion) => `${plain(criterion.name)} (${plain(criterion.mode)})`).join(", "))]),
    ...(shared.length === 0 ? [] : [`**${text.sharedSettings}**`, table(text.settingColumns, shared)]),
  ];
}

function resultsPart(input: ProjectReportInput): string[] {
  const { stages, summary } = input;
  const envelope = stages.exporting === "missing" ? null : summary?.envelope ?? null;
  const massing = stages.massing === "missing" ? null : summary?.massing ?? null;
  // The envelope's own volume over the maximum volume's: the chain's share is of the carving now, which an envelope out of date was not built from
  const maxVolume = summary?.chain?.max_volume_m3 ?? null;
  const share = envelope?.envelope_volume_m3 == null || maxVolume === null || maxVolume <= 0 ? null : envelope.envelope_volume_m3 / maxVolume;
  const lines = [
    ...(envelope?.envelope_volume_m3 == null ? [] : [text.envelope(cubic(envelope.envelope_volume_m3), share === null ? null : formatPercent(share * 100))]),
    ...(massing === null ? [] : [text.massing(input.massingFloors ?? massing.floor_area_m2_per_storey.filter((area) => area > 0).length,
                                              formatNumber(massing.total_floor_area_m2, "m²"))]),
  ];
  const outOfDate = [envelope === null ? null : stages.exporting, massing === null ? null : stages.massing].includes("out_of_date");
  return [`## ${text.resultsHeading}`, ...(lines.length === 0 ? [text.notBuilt]
    : [...(outOfDate ? [text.outOfDate] : []), lines.map((line) => `- ${line}`).join("\n")])];
}

function developPart(input: ProjectReportInput): string[] {
  const develop = input.develop;
  // Figures still held of a massing whose stage is not recorded are not the project's
  if (develop === null || input.stages.massing === "missing") return [];
  const parts = [`## ${text.developHeading}`, ...(input.stages.massing === "out_of_date" ? [text.outOfDate] : []),
    table(text.developColumns, develop.rows.map((row) => [row.label, row.floorArea, row.footprint, row.storeys, row.height]))];
  if (develop.sites !== null) {
    const columns = messages.developSiteResultColumns;
    parts.push(table([columns.site, columns.permits, columns.buildable, columns.cut, columns.extra, columns.received, columns.limit],
      [...develop.sites.rows, develop.sites.total].map((row) => [row.name, row.permits, row.reached, row.cut, row.extra, row.received, row.limit])));
  }
  if (develop.steps !== null) {
    parts.push(`**${messages.developStepsTitle}**`, table(text.stepColumns, develop.steps.map((step) =>
      [`${step.name}${step.current ? ` (${messages.developStepCurrent})` : ""}`, step.buildable, step.short, step.storeys, step.footprint])));
  }
  return parts;
}

function studyPart(study: ReportStudy): string[] {
  const card = study.card;
  const head = `### ${plain(study.name)}`;
  const metric = text.metric(plain(study.measures), card?.unit ?? "");
  if (card === null || study.state === "not_run" || study.state === "refused") return [head, metric, text.noResult];
  const standName = (stand: string) => (messages.resultBuilding[stand] ?? stand).replace(/^The /, "the ");
  // A block without points has no figures (a NaN mean): left out, as the result card leaves it out
  const hasPoints = (statistics: StudyStatistics | null): statistics is StudyStatistics => statistics !== null && !Number.isNaN(statistics.mean);
  const percent = (share: number) => formatPercent(share * 100);
  const row = (surfaces: string, statistics: StudyStatistics, maxVolumeKeptShare: number | null) => [
    surfaces, withUnit(formattedNumber(statistics.mean), card.unit), withUnit(formattedNumber(statistics.lowestTenth), card.unit),
    statistics.keptShare == null ? "–" : maxVolumeKeptShare === null ? percent(statistics.keptShare) : text.keptWithMaxVolume(percent(statistics.keptShare), percent(maxVolumeKeptShare)),
    statistics.shareAtTarget === null ? "–" : percent(statistics.shareAtTarget),
  ];
  const rows: string[][] = [];
  if (hasPoints(card.surroundings)) {
    rows.push(row(study.stand === "none" ? text.surroundingsAlone : text.surroundingsWith(standName(study.stand)), card.surroundings, card.maxVolumeKeptShare));
  }
  if (card.building !== null && hasPoints(card.building.statistics)) rows.push(row(text.facesOf(standName(card.building.stand)), card.building.statistics, null));
  if (rows.length === 0) return [head, metric, text.noResult];
  return [head, metric, ...(study.state === "out_of_date" ? [text.outOfDate] : []), table(text.studyColumns, rows),
          ...(card.sunDayStep > 1 ? [messages.resultQuick(card.sunDayStep)] : [])];
}

/** The engine's run report as the report's last part: its title and date line give way to one line saying when the run was, its
 *  headings one level down, and its folders left out of the file paths (a path says where the file was on one computer). */
function technicalPart(input: ProjectReportInput): string[] {
  if (input.runReport === null) return [];
  let date: string | null = null;
  const lines = input.runReport.replace(/\r\n/g, "\n").split("\n").filter((line) => {
    if (/^# /.test(line)) return false;
    const generated = /^\*Generated (.*)\*$/.exec(line.trim());
    if (generated === null) return true;
    const earlier = /^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2})/.exec(generated[1]);        // as reports before December 2026 wrote it
    date = earlier === null ? generated[1] : dateText(new Date(`${earlier[1]}T${earlier[2]}`));
    return false;
  }).map((line) => line
    // Its sections one level down; their subsections, below what the preview reads, as bold lines
    .replace(/^#{3,} (.*)$/, "**$1**")
    .replace(/^## /, "### ")
    // A Windows path anywhere; a POSIX path in code marks or a table cell, where a slash cannot be a division ("4,199 / 2,139")
    .replace(/[A-Za-z]:[\\/][^|`\n]*[\\/]([^\\/|`\n]+)/g, "$1")
    .replace(/`\/[^`\n]*\/([^`/\n]+)`/g, "`$1`")
    .replace(/\| \/[^|\n]*\/([^|/\n]+?) \|/g, "| $1 |"));
  const body = renamed(lines.join("\n").trim());
  if (body === "") return [];
  const stale = input.stages.exporting === "out_of_date" || input.stages.massing === "out_of_date";
  const intro = [...(date === null ? [] : [text.technicalFrom(date)]), ...(stale ? [text.outOfDate] : [])].join(" ");
  return [`## ${text.technicalHeading}`, intro, body];
}

/** A run report written before December 2026 in the app's names, which a newer one has already: its stage sections, its settings
 *  table and its cutoff; in a run of several criteria (it has a Criteria section) the sections of the last criterion say so. */
function renamed(body: string): string {
  const chain = /^### Criteria$/m.test(body);
  const name = (engine: string) => text.technicalNames[engine] ?? engine;
  return body
    .replace(/^Each criterion decides among the voxels the one before it kept\..*$/m, text.chainNote)
    .replace(/^### (Configuration|Preprocessing|Thresholding)$/gm, (_line, heading: string) => `### ${chain ? text.lastCriterion(name(heading)) : name(heading)}`)
    .replace(/^\| Parameter \| Value \|$/m, `| ${name("Parameter")} | Value |`)
    .replace(/^\| EPW \|/m, `| ${name("EPW")} |`)
    .replace(/^- \*\*Threshold value:\*\*/m, `- **${name("Threshold value")}:**`);
}

/** The project report in Markdown. */
export function projectReport(input: ProjectReportInput): string {
  const parts = [
    `# ${plain(text.title(input.projectName))}`,
    text.written(dateText(input.written), input.version),
    ...(input.runInProgress ? [text.runInProgress] : []),
    ...projectPart(input),
    ...criteriaPart(input),
    ...resultsPart(input),
    ...developPart(input),
    ...(input.studies.length === 0 ? [] : [`## ${text.studiesHeading}`, ...input.studies.flatMap(studyPart)]),
    ...technicalPart(input),
  ];
  return `${parts.filter((part) => part !== "").join("\n\n")}\n`;
}
