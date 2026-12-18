// The project report: one HTML document, with its style and pictures inside, for experts and decision makers alike. It says what was
// asked and what came out: the site, each criterion with its settings and what it removed, the massing and the studies, in tables, the
// charts of the panels (report_charts.ts) and pictures of the 3D view (report_pictures.ts). Nothing of the engine's log
// (run_report.md) is in it. A part whose result is out of date is kept and marked; a part without a result is left out, or says so.
import type { CriterionCarvingSummary, RunSummary, SkyDome } from "../api_client/client";
import type { DevelopReport, StoreyRow } from "../develop/develop_figures";
import { formatNumber, formatPercent, formattedNumber, withUnit } from "../format_numbers";
import { messages } from "../messages";
import type { StudyCard } from "../simulate/study_card";
import type { PipelineStage, StageState } from "../stages";
import { cividis } from "../viewer/colour_scales";
import { studyPaletteColour } from "../viewer/study_palettes";
import { FACING_GROUPS, type StudyStand, type StudyStatistics } from "../viewer/study_values";
import { barsChart, columnsChart, curvesChart, escapeHtml, optionsChart, pairedColumnsChart, REPORT_COLOURS, skyChart, skyColour, type BarRow, type SpreadBin } from "./report_charts";
import { facts, figure, heading, keyFigures, legend, list, notice, paragraph, picture, scale, swatch, table, type Cell } from "./report_html";
import type { KeptPicture } from "./report_pictures";
import { REPORT_STYLE } from "./report_style";

/** A criterion as its card words it, with its run's figures, scores, sky and picture. */
export interface ReportCriterion {
  id: string;
  name: string;
  colour: string;
  on: boolean;
  /** The mode's name, and its key ("irradiance"), which the score and sky titles are worded by. */
  mode: string;
  modeKey: string;
  protects: string[];
  /** The period ("21 Dec, 7 to 19 h"), the angle or the features in view; null when the criterion has none. */
  settingsLine: string | null;
  /** The other settings the user changed, as label and value. */
  changedSettings: [string, string][];
  ruleLine: string;
  /** Its figures in the run summary; null before it has run. */
  result: CriterionCarvingSummary | null;
  outOfDate: boolean;
  /** The volume (m³) by score, kept and carved, with the cutoff; null for a mode that compares no scores. */
  scores: { bins: SpreadBin[]; unit: string; cutoff: number } | null;
  sky: SkyDome | null;
  picture: KeptPicture | null;
  scoreUnit: string;
}

export interface ReportStudy {
  name: string;
  /** What the study measures, by its metric's label ("Solar energy"). */
  measures: string;
  state: "current" | "out_of_date" | "not_run" | "refused";
  stand: StudyStand;
  period: string | null;
  target: number | null;
  /** Its result card; null without a result, or when its values could not be read. */
  card: StudyCard | null;
  /** How the values of the study surfaces spread, on an empty site and with the study's geometry, as shares of the points. */
  spread: { low: number; high: number; empty: number[]; built: number[] } | null;
  picture: string | null;
  /** The ends of the picture's colour scale. */
  range: [number, number];
}

export interface ReportPictures {
  site: string | null;
  envelope: string | null;
  carvedByCriterion: string | null;
  massing: string | null;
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
  /** The site: the maximum volume's files, or the drawn sites with each one's area and max height (null for a mesh maximum volume). */
  site: { maxVolumeFiles: string[]; drawnSites: { name: string; height: number; area: number }[] | null; contextFiles: string[]; testSurfaceFiles: string[] };
  /** Whether the surroundings block sun and sky (the project settings' switch); null when not known. Said when they do not. */
  surroundingsBlock: boolean | null;
  /** The massing's storeys as the panels count them; null: the storeys with floor area. */
  massingFloors: number | null;
  voxelSize: number | null;
  criteria: ReportCriterion[];
  /** Develop's figures, in square metres. */
  develop: DevelopReport | null;
  studies: ReportStudy[];
  pictures: ReportPictures;
}

const text = messages.report;
const units = messages.units;
const NONE = "–";

const listed = (items: string[]) =>
  items.length <= 1 ? (items[0] ?? "") : `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;
const cubic = (value: number | null | undefined) => (value == null ? NONE : formatNumber(value, units.cubicMetres));
const square = (value: number) => formatNumber(value, units.squareMetres);
const percent = (share: number) => formatPercent(share * 100);
/** *row* when *shown*, as a list to spread into rows. */
const rowIf = (shown: boolean, name: string, value: () => string): [string, string][] => (shown ? [[name, value()]] : []);

function dateText(date: Date): string {
  const two = (value: number) => String(value).padStart(2, "0");
  return `${date.getDate()} ${text.months[date.getMonth()]} ${date.getFullYear()}, ${two(date.getHours())}:${two(date.getMinutes())}`;
}

const volumeAtStart = ({ volume_kept_m3: kept, volume_removed_m3: removed }: CriterionCarvingSummary) => (kept == null || removed == null ? null : kept + removed);

/** The envelope and the massing the project holds: their figures, null when not built. */
function builtOf({ stages, summary, massingFloors }: ProjectReportInput) {
  const envelope = stages.exporting === "missing" ? null : summary?.envelope?.envelope_volume_m3 ?? null;
  const massing = stages.massing === "missing" ? null : summary?.massing ?? null;
  const maxVolume = summary?.chain?.max_volume_m3 ?? null;
  return {
    maxVolume, envelope, massing,
    // From the two volumes: the chain's own share is of the carving now, which an envelope out of date was not built from
    share: envelope === null || maxVolume === null || maxVolume <= 0 ? null : envelope / maxVolume,
    storeys: massing === null ? 0 : massingFloors ?? massing.floor_area_m2_per_storey.filter((area) => area > 0).length,
  };
}

function summaryPart(input: ProjectReportInput): string[] {
  const { maxVolume, envelope, massing, share, storeys } = builtOf(input);
  const on = input.criteria.filter((criterion) => criterion.on);
  const figures = [
    ...rowIf(maxVolume !== null, cubic(maxVolume), () => text.maxVolume),
    ...rowIf(envelope !== null, cubic(envelope), () => (share === null ? text.envelope : text.envelopeShare(percent(share)))),
    ...rowIf(massing !== null, square(massing?.total_floor_area_m2 ?? 0), () => text.floorArea(storeys)),
  ];
  const outOfDate = (envelope !== null && input.stages.exporting === "out_of_date") || (massing !== null && input.stages.massing === "out_of_date");
  return [
    on.length === 0 ? "" : paragraph(text.shapedBy(on.length)),
    on.length === 0 ? "" : list(on.map(({ name, settingsLine }) => (settingsLine === null ? name : `${name}, ${settingsLine}`))),
    figures.length === 0 ? "" : keyFigures(figures),
    envelope === null && massing === null ? paragraph(text.notBuilt) : "",
    outOfDate ? notice(text.outOfDate) : "",
    picture(input.pictures.envelope, text.envelopePicture),
  ];
}

function sitePart(input: ProjectReportInput): string[] {
  const { location: { latitude, longitude, weatherFile, weatherPlace }, site } = input;
  const degrees = (value: number) => formattedNumber(Math.abs(value));
  const drawn = site.drawnSites !== null && site.drawnSites.length > 0 ? site.drawnSites : null;
  const filesOr = (files: string[]) => (files.length === 0 ? text.none : listed(files));
  return [
    heading(2, text.siteHeading),
    facts([
      [text.location, latitude === null || longitude === null ? text.notSet
        : messages.locationSummaryCoordinates(degrees(latitude), latitude >= 0, degrees(longitude), longitude >= 0)],
      [text.weatherFile, weatherFile === null ? text.none : `${weatherFile}${weatherPlace === null ? "" : ` (${weatherPlace})`}`],
      ...rowIf(input.north !== 0, text.north, () => withUnit(formattedNumber(input.north), "°")),
      ...rowIf(drawn === null, text.maxVolume, () => filesOr(site.maxVolumeFiles)),
      [text.testSurfaces, filesOr(site.testSurfaceFiles)],
      [text.context, `${filesOr(site.contextFiles)}${input.surroundingsBlock === false && site.contextFiles.length > 0 ? ` (${text.contextIgnored})` : ""}`],
    ]),
    drawn === null ? "" : table(text.siteColumns, drawn.map(({ name, area, height }) => [name, square(area), withUnit(formattedNumber(height), units.metres)])),
    picture(input.pictures.site, text.sitePicture),
  ];
}

/** What is left of the maximum volume after each criterion, each bar ending in what that criterion removed, in its colour. */
function volumeFigure(run: { criterion: ReportCriterion; result: CriterionCarvingSummary }[]): string {
  const start = volumeAtStart(run[0].result);
  if (start === null) return "";
  const rows: BarRow[] = [{ label: text.maxVolume, parts: [{ value: start, colour: REPORT_COLOURS.accent }], figure: cubic(start) }];
  for (const { criterion, result } of run) {
    rows.push({ label: text.after(criterion.name), figure: cubic(result.volume_kept_m3),
                parts: [{ value: result.volume_kept_m3 ?? 0, colour: REPORT_COLOURS.accent },
                        { value: result.volume_removed_m3 ?? 0, colour: criterion.colour, title: `${text.removed}: ${cubic(result.volume_removed_m3)}` }] });
  }
  return figure(barsChart(text.volumeCaption, rows, { labelsAbove: true }), text.volumeCaption);
}

/** What a view criterion kept of the view: by feature or target, by height, and along its rule's value. */
function viewFigures(criterion: ReportCriterion): string[] {
  const view = criterion.result?.carving?.view ?? null;
  if (view === null) return [];
  const words = messages.viewKeptResults, curveWords = messages.viewCurve, targets = view.looks_at === "targets";
  const share = (value: number | null) => (value === null ? NONE : percent(value));
  const several = view.regions.length > 1;
  const curve = view.curve ?? null, byHeight = curve?.against === "height_m";
  const along = (value: number) => (byHeight ? value : value * 100);
  return [
    table([targets ? messages.viewKeptResultsOfTargets.regionColumn : words.regionColumn, text.viewBefore, text.viewKept],
          [...view.regions.map((region) => [region.name, share(region.view_kept_start), share(region.view_kept)]),
           ...(several ? [[text.all, share(view.view_kept_start), share(view.view_kept)]] : [])], { total: several }),
    view.by_height.length < 2 ? "" : figure(
      legend([[REPORT_COLOURS.accent, text.viewKept], [REPORT_COLOURS.carved, text.viewLost]])
      + barsChart(text.viewByHeight, [...view.by_height].reverse().map((band) => ({
        label: words.band(formattedNumber(band.from_m), formattedNumber(band.to_m)), figure: share(band.view_kept),
        parts: [{ value: band.view_kept ?? 0, colour: REPORT_COLOURS.accent },
                { value: Math.max(0, (band.view_kept_start ?? 0) - (band.view_kept ?? 0)), colour: REPORT_COLOURS.carved }] }))), text.viewByHeight),
    curve === null ? "" : figure(curvesChart({
      name: curveWords.title, places: curve.points.map(({ value }) => along(value)),
      series: [{ name: curveWords.viewLine, colour: REPORT_COLOURS.accent, shares: curve.points.map((point) => point.view_kept) },
               { name: curveWords.volumeLine, colour: REPORT_COLOURS.carved, shares: curve.points.map((point) => point.volume_kept) }],
      axis: byHeight ? curveWords.axisHeight : targets ? messages.viewCurveOfTargets.axisShare : curveWords.axisShare,
      mark: { at: along(curve.chosen), label: curveWords.chosenAt(byHeight ? withUnit(formattedNumber(curve.chosen), units.metres) : percent(curve.chosen)) },
    }), curveWords.title),
  ];
}

function criterionPart(criterion: ReportCriterion, north: number): string[] {
  const { result, scores, sky, picture: kept } = criterion;
  const carving = result?.carving ?? null;
  const scoreTitle = messages.scoreOfModeWithUnit(criterion.modeKey, criterion.scoreUnit);
  const cutoff = scores === null ? null : withUnit(formattedNumber(scores.cutoff), scores.unit);
  const heights = carving?.view?.counted != null || carving?.view?.curve?.against === "height_m";
  const skyFigure = sky === null || sky.weights.length === 0 ? "" : figure(
    skyChart(messages.skyDomeLegend(criterion.modeKey), sky, north, text.compass)
    + scale("", skyColour, formattedNumber(Math.min(...sky.weights)), formattedNumber(Math.max(...sky.weights))), messages.skyDomeLegend(criterion.modeKey));
  const settings = facts([
    [text.mode, criterion.mode],
    [text.protects, criterion.protects.length === 0 ? text.none : listed(criterion.protects)],
    ...rowIf(criterion.settingsLine !== null, text.settingsName(criterion.modeKey), () => criterion.settingsLine!),
    ...criterion.changedSettings,
    [text.rule, criterion.ruleLine],
    // A cutoff the user set is the carving rule itself
    ...rowIf(cutoff !== null && criterion.ruleLine !== messages.cutoffSummary(cutoff), text.cutoff, () => cutoff!),
  ]);
  return [
    heading(3, swatch(criterion.colour, criterion.name)),
    criterion.outOfDate && carving !== null ? notice(text.outOfDate) : "",
    `<div class="beside">${settings}${skyFigure}</div>`,
    carving === null ? paragraph(text.notRun) : "",
    scores === null || scores.bins.length < 2 ? "" : figure(
      legend([[REPORT_COLOURS.accent, text.kept], [REPORT_COLOURS.carved, text.removed]])
      + columnsChart({ name: scoreTitle, bins: scores.bins, colours: [REPORT_COLOURS.accent, REPORT_COLOURS.carved], axis: scoreTitle, countAxis: text.volumeAxis,
                       mark: { at: scores.cutoff, label: messages.cutoffSummary(cutoff!) } }), text.scoresCaption),
    ...viewFigures(criterion),
    picture(kept?.image ?? null, text.keptPicture(criterion.name), kept?.range == null ? ""
      : scale(heights ? messages.keptVoxelsHeightTitle : scoreTitle, cividis, formattedNumber(kept.range[0]), formattedNumber(kept.range[1]))),
  ];
}

function criteriaPart(input: ProjectReportInput): string[] {
  const on = input.criteria.filter((criterion) => criterion.on), off = input.criteria.filter((criterion) => !criterion.on);
  const run = on.flatMap((criterion) => (criterion.result?.carving == null ? [] : [{ criterion, result: criterion.result, carving: criterion.result.carving }]));
  const shading = run.some(({ carving }) => carving.obstruction_fraction_carved !== null);
  return [
    heading(2, text.criteriaHeading),
    on.length === 0 ? paragraph(text.noCriteria) : "",
    on.length > 1 ? paragraph(text.inOrder) : "",
    ...(run.length === 0 ? [] : [
      table([...text.criteriaColumns, ...(shading ? [text.shadingRemoved] : [])], run.map(({ criterion, result, carving }): Cell[] => [
        swatch(criterion.colour, criterion.name), cubic(volumeAtStart(result)), cubic(result.volume_removed_m3), cubic(result.volume_kept_m3), formatPercent(carving.retention_pct),
        ...(shading ? [carving.obstruction_fraction_carved === null ? NONE : percent(carving.obstruction_fraction_carved)] : [])])),
      shading ? paragraph(text.shadingNote) : "",
      volumeFigure(run),
    ]),
    picture(input.pictures.carvedByCriterion, text.carvedPicture, legend(on.map(({ colour, name }) => [colour, name]))),
    ...on.flatMap((criterion) => criterionPart(criterion, input.north)),
    off.length === 0 ? "" : paragraph(text.switchedOff(listed(off.map(({ name }) => name)))),
    input.voxelSize === null || run.length === 0 ? "" : paragraph(text.resolution(withUnit(formattedNumber(input.voxelSize), units.metres))),
  ];
}

const FORM_COLOUR = REPORT_COLOURS.accent, ROOM_COLOUR = "#8dbd9c", CUT_COLOUR = "#c8776f", RECEIVED_COLOUR = "#c77700";
const PARTS_OF_STOREY: ["floorM2" | "receivedM2" | "extraM2" | "cutM2", string, string][] =
  [["floorM2", "form", FORM_COLOUR], ["receivedM2", "received", RECEIVED_COLOUR], ["extraM2", "room", ROOM_COLOUR], ["cutM2", "outside", CUT_COLOUR]];

const partsShown = (storeys: StoreyRow[]) => PARTS_OF_STOREY.filter(([key]) => storeys.some((row) => row[key] > 0));
/** The colours of the massing's parts; nothing for a massing of one part. */
const partsLegend = (storeys: StoreyRow[]) => {
  const shown = partsShown(storeys);
  return shown.length < 2 ? "" : legend(shown.map(([, part, colour]) => [colour, messages.developParts[part]]));
};

function storeysFigure(storeys: StoreyRow[]): string {
  const shown = partsShown(storeys);
  const rows = [...storeys].reverse().map((row) => ({
    label: text.storey(row.number), figure: square(row.floorM2),
    parts: shown.map(([key, part, colour]) => ({ value: row[key], colour, title: `${messages.developParts[part]}: ${square(row[key])}` })) }));
  return figure(partsLegend(storeys) + barsChart(text.byStorey, rows, { labelWidth: 110, barHeight: 16, gap: 6 }), text.storeysCaption);
}

function massingPart(input: ProjectReportInput): string[] {
  const { develop, stages, pictures } = input;
  // Figures still held of a massing whose stage is not recorded are not the project's
  if (stages.massing === "missing" || develop === null) return [];
  const { meter, sites, storeys, steps } = develop;
  const columns = messages.developSiteResultColumns;
  return [
    heading(2, text.massingHeading),
    stages.massing === "out_of_date" ? notice(text.outOfDate) : "",
    meter === null ? "" : paragraph(text.againstFar(square(meter.buildable + meter.received), square(meter.permitted), meter.figures.status)),
    picture(pictures.massing, (storeys?.rows.length ?? 0) > 1 ? text.massingPictureStoreys : text.massingPicture, partsLegend(storeys?.rows ?? [])),
    table(text.massingColumns, develop.rows.map((row) => [row.label, row.floorArea, row.footprintShare === undefined ? row.footprint : `${row.footprint} (${row.footprintShare})`, row.storeys, row.height])),
    ...(sites === null ? [] : [
      heading(3, text.bySite),
      table([columns.site, ...[columns.permits, columns.buildable, columns.cut, columns.extra, columns.received].map((name) => text.inUnit(name, units.squareMetres)), columns.limit],
            [...sites.rows, sites.total].map((row) => [row.name, row.permits, row.reached, row.cut, row.extra, row.received, row.limit]), { total: true })]),
    ...(storeys === null || storeys.rows.length < 2 ? [] : [heading(3, text.byStorey), storeysFigure(storeys.rows)]),
    ...(steps === null || steps.length === 0 ? [] : [
      heading(3, text.options),
      paragraph(text.optionsLead),
      figure(optionsChart(text.options, steps.map((step) => ({ name: step.name, figure: square(step.floorM2), footprintM2: step.footprintM2, heightM: step.heightM,
                                                              storeys: step.storeyCount, current: step.current })), text.builtOption), text.optionsCaption),
      table(text.optionColumns, steps.map((step) => [step.current ? `${step.name} (${text.builtOption.toLowerCase()})` : step.name, step.buildable, step.short, step.storeys,
                                                    withUnit(formattedNumber(step.heightM), units.metres), step.footprint]))]),
  ];
}

// A block without points has no figures (a NaN mean): left out, as the result card leaves it out
const withPoints = (statistics: StudyStatistics | null | undefined) => (statistics == null || Number.isNaN(statistics.mean) ? null : statistics);

const standName = (stand: string) => (messages.resultBuilding[stand] ?? stand).replace(/^The /, "the ");

function studyPart(study: ReportStudy): string[] {
  const { card, spread, target } = study;
  const onSurfaces = withPoints(card?.surroundings), onBuilding = withPoints(card?.building?.statistics);
  const head = [
    heading(3, study.name),
    study.state === "out_of_date" && card !== null ? notice(text.outOfDate) : "",
    facts([
      [text.measures, study.measures],
      [text.builtOnSite, messages.studyStands[study.stand] ?? study.stand],
      ...rowIf(study.period !== null, text.period, () => study.period!),
      ...rowIf(target !== null && card !== null, text.target, () => withUnit(formattedNumber(target!), card!.unit)),
      ...rowIf(card !== null && card.sunDayStep > 1, text.counted, () => messages.resultQuick(card!.sunDayStep)),
    ]),
  ];
  if (card === null || study.state === "not_run" || study.state === "refused" || (onSurfaces === null && onBuilding === null)) return [...head, paragraph(text.noResult)];
  const withTarget = target !== null, unitAxis = text.inUnit(study.measures, card.unit), stand = standName(study.stand);
  const row = (name: string, statistics: StudyStatistics): string[] => [
    name, formattedNumber(statistics.mean), formattedNumber(statistics.lowestTenth), statistics.keptShare === null ? NONE : percent(statistics.keptShare),
    ...(withTarget ? [statistics.shareAtTarget === null ? NONE : percent(statistics.shareAtTarget)] : [])];
  const figureColumns = [text.inUnit(text.mean, card.unit), text.inUnit(text.lowestTenth, card.unit), text.ofEmptySite, ...(withTarget ? [text.atTarget] : [])];
  const facing = FACING_GROUPS.flatMap((group) => {
    const statistics = withPoints(card.building?.byFacing[group]);
    return statistics === null ? [] : [{ name: messages.resultFacings[group], statistics }];
  });
  const targetMark = target === null ? null : { at: target, label: text.target };
  return [
    ...head,
    table([text.surfaces, ...figureColumns], [...(onSurfaces === null ? [] : [row(text.studySurfaces, onSurfaces)]), ...(onBuilding === null ? [] : [row(text.facesOf(stand), onBuilding)])]),
    card.maxVolumeKeptShare === null || onSurfaces?.keptShare == null ? ""
      : paragraph(text.comparedWithMaxVolume(stand, percent(onSurfaces.keptShare), percent(card.maxVolumeKeptShare))),
    picture(study.picture, text.studyPicture, scale(unitAxis, (share) => studyPaletteColour("magma", share), formattedNumber(study.range[0]), formattedNumber(study.range[1]))),
    spread === null || study.stand === "none" ? "" : figure(
      legend([[REPORT_COLOURS.grey, text.emptySite], [REPORT_COLOURS.accent, text.withBuilt(stand)]])
      + pairedColumnsChart({ name: unitAxis, low: spread.low, high: spread.high, before: spread.empty, after: spread.built, axis: unitAxis, countAxis: text.shareOfSurfaces, mark: targetMark }),
      text.spreadCaption),
    ...(facing.length < 2 ? [] : [
      heading(4, text.byFacing(stand)),
      table([text.facing, ...figureColumns], facing.map(({ name, statistics }) => row(name, statistics))),
      figure(barsChart(unitAxis, facing.map(({ name, statistics }) => ({
        label: name, figure: withUnit(formattedNumber(statistics.mean), card.unit), parts: [{ value: statistics.mean, colour: REPORT_COLOURS.accent }] })), { labelWidth: 110 }),
             text.facingCaption)]),
  ];
}

const studiesPart = (input: ProjectReportInput) => (input.studies.length === 0 ? [] : [heading(2, text.studiesHeading), ...input.studies.flatMap(studyPart)]);

/** The project report as one HTML document. */
export function projectReport(input: ProjectReportInput): string {
  const parts = [
    heading(1, input.projectName),
    `<p class="about">${escapeHtml(text.written(dateText(input.written), input.version))}</p>`,
    input.runInProgress ? notice(text.runInProgress) : "",
    ...summaryPart(input), ...sitePart(input), ...criteriaPart(input), ...massingPart(input), ...studiesPart(input),
  ];
  return ["<!DOCTYPE html>", `<html lang="en">`, "<head>", `<meta charset="utf-8">`, `<meta name="viewport" content="width=device-width, initial-scale=1">`,
          `<title>${escapeHtml(text.title(input.projectName))}</title>`, `<style>${REPORT_STYLE}</style>`, "</head>", "<body>", "<main>",
          ...parts.filter((part) => part !== ""), "</main>", "</body>", "</html>", ""].join("\n");
}
