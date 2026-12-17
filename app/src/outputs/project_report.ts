// The project report: a Markdown document of what was asked, what was run with which settings and what came out, written from the
// figures the panels show (the run summary, the Develop figures, the studies' result cards), for experts and decision makers alike.
// No engine words (voxels, rays, timings, paths): those are in the run report, which the last part points to. A part whose result
// is out of date is kept and marked. Text only for now; pictures of the 3D view come with snapshots (reporting design, 2026-12-17).
import type { RunSummary } from "../api_client/client";
import type { DevelopReport } from "../develop/develop_figures";
import { formatNumber, formatPercent, formattedNumber, withUnit } from "../format_numbers";
import { messages } from "../messages";
import { resultLinesOf } from "../simulate/ResultCard";
import type { StudyCard } from "../simulate/study_card";
import type { PipelineStage, StageState } from "../stages";
import type { StudyStand } from "../viewer/study_values";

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
  hasRunReport: boolean;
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
  const lines = [
    location.latitude === null || location.longitude === null ? text.noLocation
      : text.location(withUnit(formattedNumber(location.latitude), "°"), withUnit(formattedNumber(location.longitude), "°")),
    location.weatherFile === null ? text.noWeatherFile : text.weatherFile(location.weatherFile, location.weatherPlace),
    ...(input.north === 0 ? [] : [text.north(withUnit(formattedNumber(input.north), "°"))]),
    site.drawnSites !== null && site.drawnSites.length > 0
      ? text.drawnSites(site.drawnSites.length, listed(site.drawnSites.map((each) => text.siteHeight(each.name, withUnit(formattedNumber(each.height), messages.units.metres)))))
      : site.maxVolumeFiles.length > 0 ? text.maxVolumeFiles(listed(site.maxVolumeFiles)) : text.noSite,
    ...(input.summary?.chain?.max_volume_m3 == null ? [] : [text.maxVolume(cubic(input.summary.chain.max_volume_m3))]),
    text.context(site.contextFiles.length === 0 ? text.none : listed(site.contextFiles)),
    text.testSurfaces(site.testSurfaceFiles.length === 0 ? text.none : listed(site.testSurfaceFiles)),
  ];
  return [`## ${text.projectHeading}`, lines.map((line) => `- ${plain(line)}`).join("\n")];
}

function runPart(input: ProjectReportInput): string[] {
  const on = input.criteria.filter((criterion) => criterion.on);
  const off = input.criteria.filter((criterion) => !criterion.on);
  const lines = on.map((criterion, index) => {
    const parts = [criterion.mode, ...(criterion.protects.length === 0 ? [] : [text.protecting(listed(criterion.protects))]),
                   ...(criterion.settingsLine === null ? [] : [criterion.settingsLine]), criterion.ruleLine].map(plain).join(", ");
    const result = criterion.resultLine === null ? "" : ` ${criterion.resultLine}.`;
    return `${index + 1}. ${text.criterionLine(plain(criterion.name), parts)}${result}${criterion.outOfDate ? ` ${text.outOfDate}` : ""}`;
  });
  const surroundings = input.surroundingsBlock ?? null;
  const shared = [...(input.sharedSettings ?? []),
    ...(surroundings === null || input.site.contextFiles.length === 0 ? [] : [[text.surroundingsOn, surroundings ? text.yes : text.no] as [string, string]])];
  return [
    `## ${text.runHeading}`,
    ...(input.criteria.length === 0 ? [text.noCriteria] : []),
    ...(lines.length === 0 ? [] : [lines.join("\n")]),
    ...(off.length === 0 ? [] : [text.switchedOff(off.map((criterion) => `**${plain(criterion.name)}** (${plain(criterion.mode)})`).join(", "))]),
    ...(shared.length === 0 ? [] : [`**${text.sharedSettings}**`, table(text.settingColumns, shared)]),
  ];
}

function outcomePart(input: ProjectReportInput): string[] {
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
  return [`## ${text.outcomeHeading}`, ...(lines.length === 0 ? [text.notBuilt]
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
  const measures = text.measures(plain(study.measures), card?.unit ?? "");
  if (card === null || study.state === "not_run" || study.state === "refused") return [head, measures, text.noResult];
  const standName = (stand: string) => (messages.resultBuilding[stand] ?? stand).replace(/^The /, "the ");
  const lines: string[] = [];
  // A block without points has no figures (a NaN mean): left out, as the result card leaves it out
  const hasPoints = (statistics: { mean: number } | null) => statistics !== null && !Number.isNaN(statistics.mean);
  if (card.surroundings !== null && hasPoints(card.surroundings)) {
    const standing = study.stand === "none" ? text.nothingStanding : text.standing(standName(study.stand));
    lines.push(`- ${standing}: ${resultLinesOf(card.surroundings, card.unit, card.maxVolumeKeptShare).join(", ")}`);
  }
  if (card.building !== null && hasPoints(card.building.statistics)) {
    lines.push(`- ${text.onFaces(standName(card.building.stand))}: ${resultLinesOf(card.building.statistics, card.unit).join(", ")}`);
  }
  if (lines.length === 0) return [head, measures, text.noResult];
  return [head, measures, ...(study.state === "out_of_date" ? [text.outOfDate] : []), lines.join("\n"),
          ...(card.sunDayStep > 1 ? [messages.resultQuick(card.sunDayStep)] : [])];
}

/** The project report in Markdown. */
export function projectReport(input: ProjectReportInput): string {
  const parts = [
    `# ${plain(text.title(input.projectName))}`,
    text.written(dateText(input.written), input.version),
    ...(input.runInProgress ? [text.runInProgress] : []),
    ...projectPart(input),
    ...runPart(input),
    ...outcomePart(input),
    ...developPart(input),
    ...(input.studies.length === 0 ? [] : [`## ${text.surroundingsHeading}`, ...input.studies.flatMap(studyPart)]),
    `## ${text.checkHeading}`,
    input.hasRunReport ? text.runReport : text.noRunReport,
  ];
  return `${parts.filter((part) => part !== "").join("\n\n")}\n`;
}
