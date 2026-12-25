// The project report: one HTML document, with its style and pictures inside, for experts and decision makers alike. It starts with the
// input data (geometry, weather, settings, criteria) and goes on with the results: the carved envelope, each criterion, the massing and
// its alternatives, and the studies, in tables, the charts of the panels (report_charts.ts) and pictures of the 3D view
// (report_pictures.ts). The contents come before them, and the rules and tolerances of the view studies and the terms the report
// uses after them, in a table each. Nothing of the engine's log (run_report.md) is in it. A part whose result is out of date is kept and marked; a
// part without a result is left out, or says so. Titles and captions say what is shown, not what to think of it.
import type { CriterionCarvingSummary, RunSummary, SkyDome } from "../api_client/client";
import { askedShareText, reachedShareText } from "../criteria/performance_curve";
import type { DevelopReport, StepRow, StoreyRow } from "../develop/develop_figures";
import { formatNumber, formatPercent, formattedNumber, withUnit } from "../format_numbers";
import { messages } from "../messages";
import type { StudyCard } from "../simulate/study_card";
import type { ViewStudyCard } from "../simulate/view_study_card";
import { viewCaseName, viewPercent, viewComparisonOf, viewFeatureCasesOf, viewMethodOf, viewpointLineOf, viewSurfaceNotesOf, viewWarningsOf } from "../simulate/view_study_words";
import { settingView } from "../settings_form/presentation";
import type { PipelineStage, StageState } from "../stages";
import { DEFAULT_STANDING_SLOPE } from "../viewer/viewpoint";
import { cividis } from "../viewer/colour_scales";
import { studyPaletteColour, valuePaletteOf } from "../viewer/study_palettes";
import type { StudyStand, StudyStatistics } from "../viewer/study_values";
import { COMPASS_ORIENTATIONS, type OrientationRow } from "./orientations";
import { barsChart, chainCharts, columnsChart, curvesChart, escapeHtml, optionsChart, orientationChart, REPORT_COLOURS, shareColour, skyChart, skyColour, type BarRow, type ChainStep, type SpreadBin } from "./report_charts";
import { facts, figure, frontHeading, heading, keyFigures, legend, notice, numbered, pair, paragraph, pictureGrid, picture, scale, swatch, table, withContents, type Cell } from "./report_html";
import type { KeptPicture, SurfaceSetPicture } from "./report_pictures";
import { pageStyle, REPORT_STYLE } from "./report_style";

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
  /** The metric's name ("solar_energy"), which its definition is found by. */
  metric: string;
  /** What the study measures, by its metric's label ("Solar energy"). */
  measures: string;
  state: "current" | "out_of_date" | "not_run" | "refused";
  stand: StudyStand;
  period: string | null;
  target: number | null;
  /** Its result card; null without a result, when its values could not be read, or for a view study, which has *view* instead. */
  card: StudyCard | null;
  view: ViewStudyCard | null;
  /** What it is measured on ("Ground", set names), and the area of those surfaces in m². */
  measuredOn: string[];
  area: number;
  /** The area of the ground the study's building stands on, left out of the figures and of *area*; 0 for none. */
  areaUnderBuilding: number;
  /** The area left out of a view study because it does not suit the viewpoint, m². */
  areaUnsuitable: number;
  /** The figures on those surfaces in each case simulated, from the empty site on; empty without a result. */
  cases: { stand: StudyStand; statistics: StudyStatistics }[];
  surfacesByOrientation: OrientationRow[];
  /** The building's own faces. */
  buildingByOrientation: OrientationRow[];
  picture: string | null;
  /** The ends of the picture's colour scale. */
  range: [number, number];
}

export interface ReportPictures {
  site: string | null;
  testSurfaceSets: SurfaceSetPicture[];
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
  /** The site's latitude and longitude (null when not set), the listed city it is near when the service names one, and the
   * weather file with the place it names. */
  location: { latitude: number | null; longitude: number | null; weatherFile: string | null; weatherPlace: string | null;
              nearCity?: { name: string; country: string } | null };
  north: number;
  /** The site: the maximum volume's files, or the drawn sites with each one's area and max height (null for a mesh maximum volume). */
  site: { maxVolumeFiles: string[]; drawnSites: { name: string; height: number; area: number }[] | null; contextFiles: string[]; terrainFiles: string[]; distantFeatures: string[]; drawnFeatures: { name: string; colour: string }[]; testSurfaceFiles: string[] };
  /** Whether the surroundings block sun and sky (the project settings' switch); null when not known. Said when they do not. */
  surroundingsBlock: boolean | null;
  /** The massing's storeys as the panels count them; null: the storeys with floor area. */
  massingFloors: number | null;
  voxelSize: number | null;
  /** The settings listed with the input data, as label and value. */
  keySettings: [string, string][];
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
/** A share a criterion reached, with one decimal as its panel writes it ("74.6 %"): whole, 74.6 % of 75 % required would read as reached. */
const reachedPercent = (share: number) => formatNumber(share * 100, units.percent, 1);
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

function inputPart(input: ProjectReportInput): string[] {
  const { location: { latitude, longitude, weatherFile, weatherPlace, nearCity = null }, site, criteria } = input;
  const degrees = (value: number) => formattedNumber(Math.abs(value));
  const coordinates = latitude === null || longitude === null ? null
    : messages.locationSummaryCoordinates(degrees(latitude), latitude >= 0, degrees(longitude), longitude >= 0);
  const drawn = site.drawnSites !== null && site.drawnSites.length > 0 ? site.drawnSites : null;
  const filesOr = (files: string[]) => (files.length === 0 ? text.none : listed(files));
  const on = criteria.filter((criterion) => criterion.on), off = criteria.filter((criterion) => !criterion.on);
  const shown: [string, string][] = [[REPORT_COLOURS.volume, text.maxVolume], ...(site.testSurfaceFiles.length === 0 ? [] : [[REPORT_COLOURS.accent, text.testSurfaces] as [string, string]]),
                                     ...(site.contextFiles.length === 0 ? [] : [[REPORT_COLOURS.context, text.context] as [string, string]]),
                                     ...(site.terrainFiles.length === 0 ? [] : [[REPORT_COLOURS.terrain, text.terrain] as [string, string]]),
                                     ...site.drawnFeatures.map(({ name, colour }): [string, string] => [colour, name])];
  return [
    heading(2, text.inputHeading),
    picture(input.pictures.site, site.drawnFeatures.length === 0 ? text.inputPicture : text.inputPictureFeatures, legend(shown)),
    facts([
      [text.maxVolume, drawn === null ? filesOr(site.maxVolumeFiles) : text.drawnSites(drawn.length)],
      [text.testSurfaces, filesOr(site.testSurfaceFiles)],
      [text.context, `${filesOr(site.contextFiles)}${input.surroundingsBlock === false && site.contextFiles.length > 0 ? ` (${text.contextIgnored})` : ""}`],
      [text.terrain, filesOr(site.terrainFiles)],
      ...rowIf(site.distantFeatures.length > 0, text.distantFeatures, () => listed(site.distantFeatures)),
      [text.weatherFile, weatherFile === null ? text.none : `${weatherFile}${weatherPlace === null ? "" : ` (${weatherPlace})`}`],
      [text.location, coordinates === null ? text.notSet
        : nearCity === null ? coordinates : messages.locationNamedAfterCity(nearCity.name, nearCity.country, coordinates)],
      ...input.keySettings,
    ]),
    // With one set, the first picture shows it
    input.pictures.testSurfaceSets.length < 2 ? "" : figure(pictureGrid(input.pictures.testSurfaceSets.map(({ name, areaM2, image }) => ({ image, name, note: square(areaM2) }))), text.surfaceSets),
    drawn === null ? "" : table(text.siteColumns, drawn.map(({ name, area, height }) => [name, square(area), withUnit(formattedNumber(height), units.metres)]), { caption: text.sitesTable }),
    heading(3, text.criteriaHeading),
    on.length === 0 ? paragraph(text.none) : table(text.criteriaColumns, on.map((criterion): Cell[] => [
      swatch(criterion.colour, criterion.name), criterion.mode, criterion.protects.length === 0 ? text.none : listed(criterion.protects), criterion.settingsLine ?? NONE, criterion.ruleLine]),
      { words: true, caption: text.criteriaTable }),
    off.length === 0 ? "" : facts([[text.switchedOff, listed(off.map(({ name }) => name))]]),
  ];
}

/**
 * The maximum volume in m³, as a criterion's own carving gives it: the volume the carving started with, times the voxels of the maximum
 * volume over the voxels it received. The first criterion listed need not have been carved first (the one before it switched off since,
 * the list reordered), so what it started with is not the maximum volume by itself. A carving that does not report the two counts (one of
 * an earlier version) gives what it started with. Null without the volumes, and for a criterion that received nothing or whose maximum
 * volume is empty: there is nothing to give shares of.
 */
function maximumVolumeOf({ result, carving }: { result: CriterionCarvingSummary; carving: NonNullable<CriterionCarvingSummary["carving"]> }): number | null {
  const start = volumeAtStart(result);
  if (start === null || start <= 0) return null;
  return carving.voxels_max_volume == null || carving.voxels_occupied <= 0 ? start : (start * carving.voxels_max_volume) / carving.voxels_occupied;
}

/** What is left of the maximum volume (*start*, in m³) after each criterion, each bar ending in what that criterion removed, in its colour. */
function volumeFigure(run: { criterion: ReportCriterion; result: CriterionCarvingSummary }[], start: number | null): string {
  if (start === null) return "";
  const rows: BarRow[] = [{ label: text.maxVolume, parts: [{ value: start, colour: REPORT_COLOURS.accent }], figure: cubic(start) }];
  for (const { criterion, result } of run) {
    rows.push({ label: text.after(criterion.name), figure: cubic(result.volume_kept_m3),
                parts: [{ value: result.volume_kept_m3 ?? 0, colour: REPORT_COLOURS.accent },
                        { value: result.volume_removed_m3 ?? 0, colour: criterion.colour, title: `${text.removed}: ${cubic(result.volume_removed_m3)}` }] });
  }
  return figure(barsChart(text.volumeCaption, rows, { labelsAbove: true }), text.volumeCaption);
}

/** A view criterion has no performance: it has the view kept, as on its card. */
const viewKeptOf = (criterion: ReportCriterion, carving: NonNullable<CriterionCarvingSummary["carving"]>) =>
  (criterion.modeKey === "view" ? carving.view?.view_kept ?? null : null);

/** The chain as a process, from the maximum volume (*start*, in m³) down: before each criterion what is set for it (its carving rule, its
 *  test surfaces, its period or setting), after it the volume it kept and what it keeps of its own measure. The envelope ends the chain
 *  when it is built from this carving; an envelope out of date was built from another one. A long chain is several figures (chainCharts). */
function chainFigure(run: { criterion: ReportCriterion; result: CriterionCarvingSummary; carving: NonNullable<CriterionCarvingSummary["carving"]> }[], start: number | null,
                     input: ProjectReportInput): string {
  if (start === null) return "";
  const words = text.chain;
  const ofMaxVolume = (volume: number) => words.ofMaxVolume(percent(volume / start));
  const steps: ChainStep[] = run.map(({ criterion, result, carving }) => {
    const viewKept = viewKeptOf(criterion, carving), kept = result.volume_kept_m3;
    return {
      name: criterion.name, mode: criterion.mode, colour: criterion.colour,
      inputs: [{ text: criterion.ruleLine },
               ...(criterion.protects.length === 0 ? [] : [{ text: listed(criterion.protects), muted: true }]),
               ...(criterion.settingsLine === null ? [] : [{ text: criterion.settingsLine, muted: true }])],
      outputs: [{ text: cubic(kept), strong: true },
                ...(kept == null ? [] : [{ text: ofMaxVolume(kept), muted: true }]),
                ...(carving.performance != null ? [{ text: words.performance(reachedShareText(carving.performance)) }] : viewKept !== null ? [{ text: words.viewKept(reachedPercent(viewKept)) }] : [])],
    };
  });
  const { envelope } = builtOf(input);
  const end = envelope === null || input.stages.exporting !== "current" ? null : { title: text.envelope, lines: [cubic(envelope), ofMaxVolume(envelope)] };
  // A chain too long for a page goes on in a further drawing, each a figure with its caption
  const captions = { first: words.caption, continued: words.captionContinued };
  const drawings = chainCharts(captions, { title: text.maxVolume, lines: [cubic(start)] }, steps, end, { inputs: words.inputs, outputs: words.outputs });
  return drawings.map((drawing, index) => figure(drawing, index === 0 ? captions.first : captions.continued)).join("");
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
  // The share selected is the share required, written as it was typed ("82.5 %")
  const selected = curve === null ? "" : byHeight ? withUnit(formattedNumber(curve.chosen), units.metres) : askedShareText(curve.chosen);
  return [
    table([targets ? messages.viewKeptResultsOfTargets.regionColumn : words.regionColumn, text.viewBefore, text.viewKept],
          [...view.regions.map((region) => [region.name, share(region.view_kept_start), share(region.view_kept)]),
           ...(several ? [[text.all, share(view.view_kept_start), share(view.view_kept)]] : [])], { total: several, caption: text.viewTable }),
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
      mark: { at: along(curve.chosen), label: curveWords.chosenAt(selected) },
    }), text.viewCurve(selected)),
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
    + scale("", skyColour, formattedNumber(Math.min(...sky.weights)), formattedNumber(Math.max(...sky.weights))), `${messages.skyDomeLegend(criterion.modeKey)}.`);
  const settings = facts([
    ...rowIf(result !== null && carving !== null, text.volumeRemoved, () => cubic(result!.volume_removed_m3)),
    ...rowIf(result !== null && carving !== null, text.volumeKept, () => cubic(result!.volume_kept_m3)),
    [text.rule, criterion.ruleLine],
    // A cutoff the user set is the carving rule itself
    ...rowIf(cutoff !== null && criterion.ruleLine !== messages.cutoffSummary(cutoff), text.cutoff, () => cutoff!),
    ...criterion.changedSettings,
  ]);
  return [
    heading(3, swatch(criterion.colour, criterion.name)),
    criterion.outOfDate && carving !== null ? notice(text.outOfDate) : "",
    `<div class="beside">${settings}${skyFigure}</div>`,
    carving === null ? paragraph(text.noResult) : "",
    scores === null || scores.bins.length < 2 ? "" : figure(
      legend([[REPORT_COLOURS.accent, text.kept], [REPORT_COLOURS.carved, text.removed]])
      + columnsChart({ name: scoreTitle, bins: scores.bins, colours: [REPORT_COLOURS.accent, REPORT_COLOURS.carved], axis: scoreTitle, countAxis: text.volumeAxis,
                       mark: { at: scores.cutoff, label: messages.cutoffSummary(cutoff!) } }), text.scoresCaption(messages.scoreOfModeWithUnit(criterion.modeKey, ""))),
    ...viewFigures(criterion),
    picture(kept?.image ?? null, heights ? text.keptPictureHeights : text.keptPicture(messages.scoreOfModeWithUnit(criterion.modeKey, "")), kept?.range == null ? ""
      : scale(heights ? messages.keptVoxelsHeightTitle : scoreTitle, cividis, formattedNumber(kept.range[0]), formattedNumber(kept.range[1]))),
  ];
}

function envelopePart(input: ProjectReportInput): string[] {
  const { maxVolume, envelope, share } = builtOf(input);
  const on = input.criteria.filter((criterion) => criterion.on);
  const run = on.flatMap((criterion) => (criterion.result?.carving == null ? [] : [{ criterion, result: criterion.result, carving: criterion.result.carving }]));
  // The maximum volume the chain drawing and the bars start from, as the first carving listed gives it
  const maximumVolume = run.length === 0 ? null : maximumVolumeOf(run[0]);
  const performances = run.some(({ carving }) => carving.performance != null), views = run.some(({ criterion, carving }) => viewKeptOf(criterion, carving) !== null);
  // The share required and the share reached; a carving at a cutoff from the config was asked none
  const performanceCells = ({ performance }: (typeof run)[number]["carving"]): Cell[] => (
    performance == null ? [NONE, NONE] : [performance.asked == null ? NONE : askedShareText(performance.asked), reachedShareText(performance)]);
  const viewKeptCell = (share: number | null) => (share === null ? NONE : reachedPercent(share));
  const figures = [...rowIf(maxVolume !== null, cubic(maxVolume), () => text.maxVolume),
                   ...rowIf(envelope !== null, cubic(envelope), () => (share === null ? text.envelope : text.envelopeShare(percent(share))))];
  return [
    heading(2, text.envelopeHeading),
    figures.length === 0 ? "" : keyFigures(figures),
    envelope === null ? paragraph(text.envelopeNotBuilt) : input.stages.exporting === "out_of_date" ? notice(text.outOfDate) : "",
    picture(input.pictures.envelope, text.envelopePicture),
    ...(run.length === 0 ? [] : [
      heading(3, text.stepsHeading),
      // The drawing puts the settings of today beside the results of the last carving, and the table and the bars are that carving's too.
      // Said here, since the notice at the top of the section is the envelope's and a project without an envelope has none
      run.some(({ criterion }) => criterion.outOfDate) ? notice(text.outOfDate) : "",
      chainFigure(run, maximumVolume, input),
      table([...text.stepColumns, ...(performances ? [text.performanceRequired, text.performanceReached] : []), ...(views ? [text.viewKept] : [])], run.map(({ criterion, result, carving }, index): Cell[] => [
        swatch(criterion.colour, `${index + 1}. ${criterion.name}`), cubic(volumeAtStart(result)), cubic(result.volume_removed_m3), cubic(result.volume_kept_m3), formatPercent(carving.retention_pct),
        ...(performances ? performanceCells(carving) : []), ...(views ? [viewKeptCell(viewKeptOf(criterion, carving))] : [])]),
        { caption: text.stepsTable }),
      volumeFigure(run, maximumVolume),
    ]),
    picture(input.pictures.carvedByCriterion, text.carvedPicture, legend(on.map(({ colour, name }) => [colour, name]))),
    ...(on.length === 0 ? [] : [heading(2, text.byCriterionHeading), ...on.flatMap((criterion) => criterionPart(criterion, input.north))]),
  ];
}

const FORM_COLOUR = REPORT_COLOURS.accent, ROOM_COLOUR = "#8dbd9c", CUT_COLOUR = "#c8776f", RECEIVED_COLOUR = "#c77700";
const PARTS_OF_STOREY: ["floorM2" | "receivedM2" | "extraM2" | "cutM2", string, string][] =
  [["floorM2", text.massingParts.form, FORM_COLOUR], ["receivedM2", text.massingParts.received, RECEIVED_COLOUR], ["extraM2", text.massingParts.room, ROOM_COLOUR],
   ["cutM2", text.massingParts.outside, CUT_COLOUR]];

const partsShown = (storeys: StoreyRow[]) => PARTS_OF_STOREY.filter(([key]) => storeys.some((row) => row[key] > 0));
/** The colours of the massing's parts; nothing for a massing of one part. */
const partsLegend = (storeys: StoreyRow[]) => {
  const shown = partsShown(storeys);
  return shown.length < 2 ? "" : legend(shown.map(([, part, colour]) => [colour, part]));
};

function storeysFigure(storeys: StoreyRow[]): string {
  const shown = partsShown(storeys);
  const rows = [...storeys].reverse().map((row) => ({
    label: text.storey(row.number), figure: square(row.floorM2),
    parts: shown.map(([key, part, colour]) => ({ value: row[key], colour, title: `${part}: ${square(row[key])}` })) }));
  return figure(partsLegend(storeys) + barsChart(text.byStorey, rows, { labelWidth: 110, barHeight: 16, gap: 6 }), text.storeysCaption);
}

// Alternatives whose floor area, footprint and height differ by less than this share are the same massing to a reader
const ALIKE_SHARE = 0.02;

/** Whether the alternatives are nearly the same massing: as many storeys, and floor area, footprint and height within ALIKE_SHARE. */
export function stepsAlike(steps: StepRow[]): boolean {
  const alike = (values: number[]) => Math.max(...values) - Math.min(...values) <= ALIKE_SHARE * Math.max(...values);
  return new Set(steps.map((step) => step.storeyCount)).size === 1
    && [steps.map((step) => step.floorM2), steps.map((step) => step.footprintM2), steps.map((step) => step.heightM)].every(alike);
}

function massingPart(input: ProjectReportInput): string[] {
  const { develop, stages, pictures } = input;
  // Figures still held of a massing whose stage is not recorded are not the project's
  if (stages.massing === "missing" || develop === null) return [];
  const { massing, storeys: storeyCount } = builtOf(input);
  const { meter, sites, storeys, steps } = develop;
  const columns = messages.developSiteResultColumns;
  const selected = steps?.find((step) => step.current);
  return [
    heading(2, text.massingHeading),
    paragraph(text.massingLead),
    stages.massing === "out_of_date" ? notice(text.outOfDate) : "",
    massing === null ? "" : keyFigures([[square(massing.total_floor_area_m2), text.floorArea(storeyCount)],
                                        ...(meter === null ? [] : [[square(meter.permitted), text.farPermits] as [string, string]])]),
    picture(pictures.massing, (storeys?.rows.length ?? 0) > 1 ? text.massingPictureStoreys : text.massingPicture, partsLegend(storeys?.rows ?? [])),
    table(text.massingColumns, develop.rows.map((row) => [text.massingRows[row.kind] ?? row.label, row.floorArea,
      row.footprintShare === undefined ? row.footprint : `${row.footprint} (${row.footprintShare})`, row.storeys, row.height]), { caption: text.massingTable }),
    ...(sites === null ? [] : [
      table([columns.site, ...[columns.permits, columns.buildable, columns.cut, columns.extra, columns.received].map((name) => text.inUnit(name, units.squareMetres)), columns.limit],
            [...sites.rows, sites.total].map((row) => [row.name, row.permits, row.reached, row.cut, row.extra, row.received, row.limit]), { total: true, caption: text.bySite })]),
    ...(storeys === null || storeys.rows.length < 2 ? [] : [storeysFigure(storeys.rows)]),
    ...(steps === null || steps.length === 0 ? [] : [
      heading(3, text.options),
      ...(stepsAlike(steps) ? [paragraph(text.optionsAlike)] : [
      paragraph(`${text.optionsLead(steps.length)}${selected === undefined ? "" : ` ${text.optionsSelected(selected.name)}`}`),
      figure(optionsChart(text.options, steps.map((step) => ({ name: step.name, figure: square(step.floorM2), footprintM2: step.footprintM2, heightM: step.heightM,
                                                              storeys: step.storeyCount, current: step.current })), text.selected), text.optionsCaption),
      table(text.optionColumns, steps.map((step) => [step.current ? `${step.name} (${text.selected.toLowerCase()})` : step.name, step.buildable, step.short, step.storeys,
                                                    withUnit(formattedNumber(step.heightM), units.metres), step.footprint]), { caption: text.optionsTable })])]),
  ];
}

// With one decimal: on wide study surfaces two cases often differ by less than a whole percent
const finePercent = (share: number | null) => (share === null ? NONE : formatNumber(share * 100, units.percent, 1));
/** What is lost, from the share that is kept. */
const reductionOf = (keptShare: number | null) => (keptShare === null ? null : Math.max(0, 1 - keptShare));
const standName = (stand: string) => (messages.resultBuilding[stand] ?? stand).replace(/^The /, "the ");

/** One octagon: the flat surfaces in the centre and the eight directions around, each with the figure *figureOf* gives it (0 to 1 on the
 *  scale *colourAt*). */
function octagon(title: string, rows: OrientationRow[], figureOf: (row: OrientationRow) => { share: number; figure: string } | null, colourAt: (share: number) => string): { title: string; drawing: string } {
  const cellOf = (orientation: string) => {
    const row = rows.find((each) => each.orientation === orientation), held = row === undefined ? null : figureOf(row);
    return held === null ? null : { colour: colourAt(held.share), figure: held.figure };
  };
  return { title, drawing: orientationChart(title, { up: cellOf("up"), around: COMPASS_ORIENTATIONS.map(cellOf), compass: text.octagonCompass }) };
}

/** The colour of a share of a study's colour range, as Simulate draws its values. */
const valueColourOf = (study: ReportStudy) => (share: number) => studyPaletteColour(valuePaletteOf(study.view?.from), share);

/** The mean values by orientation, and by how much they are lower than on the empty site (for the building's own faces: than without
 *  self-shading), as a pair of octagons and their table; nothing for surfaces that all face one way. Without *words* nothing is compared:
 *  one octagon, of the means. */
function orientationFigures(study: ReportStudy, rows: OrientationRow[], unit: string, name: string, comparison: { compared: string; reduction: string } | null): string[] {
  const words = study.stand === "none" ? null : comparison;       // the empty site is not compared with itself
  if (rows.length < 2) return [];
  const [low, high] = study.range, colourOf = valueColourOf(study);
  const axis = text.inUnit(study.measures, unit);
  const mean = (value: number | null) => (value === null ? null : { share: high > low ? (value - low) / (high - low) : 0, figure: formattedNumber(value) });
  const reductions = rows.map(({ statistics: { keptShare } }) => reductionOf(keptShare) ?? 0);
  const top = Math.max(0.1, Math.ceil(Math.max(...reductions) * 10 - 1e-9) / 10);        // the colours run to the next 10 %
  const means = octagon(text.meanOf(study.measures), rows, (row) => mean(row.statistics.mean), colourOf);
  means.drawing += scale(axis, colourOf, formattedNumber(low), formattedNumber(high));
  const reduced = words === null ? [] : [
    octagon(words.reduction, rows, ({ statistics: { keptShare } }) => {
      const reduction = reductionOf(keptShare);
      return reduction === null ? null : { share: reduction / top, figure: percent(reduction) };
    }, shareColour)];
  for (const each of reduced) each.drawing += scale(each.title, shareColour, percent(0), percent(top));
  return [
    heading(4, name),
    figure(pair([means, ...reduced]), text.octagonCaption(study.measures)),
    table([text.orientation, text.surfaceShare, text.inUnit(text.mean, unit), text.inUnit(text.lowestTenth, unit), ...(words === null ? [] : [text.inUnit(words.compared, unit), words.reduction])],
          rows.map(({ orientation, share, statistics, emptyMean }) => [text.orientationNames[orientation], percent(share), formattedNumber(statistics.mean), formattedNumber(statistics.lowestTenth),
                                                                      ...(words === null ? [] : [emptyMean === null ? NONE : formattedNumber(emptyMean), finePercent(reductionOf(statistics.keptShare))])]), { caption: text.orientationTable(study.measures) }),
  ];
}

/** The surfaces left out of a view study because they do not suit its viewpoint, with their slope, area and share. */
const unsuitableLine = (view: ViewStudyCard, area: number) =>
  text.withArea(text.unsuitableSurfaces[view.viewpoint](formattedNumber(view.method?.standing_max_slope_deg ?? DEFAULT_STANDING_SLOPE)), `${square(area)}, ${viewPercent(view.unsuitableShare * 100)}`);

/** The results of a view study from its viewpoint: its scenarios in one table (a study of the building has one), then the distant features,
 *  the notes and the orientations. The surfaces left out are among the facts above them, so a warning says only what else is questionable. */
function viewPart(study: ReportStudy, view: ViewStudyCard): string[] {
  const { target, measures } = study, stand = standName(study.stand), ofBuilding = view.from === "building";
  const comparison = viewComparisonOf(view), seen = messages.viewpointLegend[view.viewpoint];
  const header = [text.caseColumn, text.inUnit(text.mean, view.unit), text.inUnit(text.lowestTenth, view.unit), ...(comparison === null ? [] : [text.viewReduction]), ...(target === null ? [] : [text.atTarget])];
  const cases = viewFeatureCasesOf(view);
  return [
    ...viewWarningsOf(view, study.areaUnsuitable > 0 && view.rows.length > 0).map((warning) => notice(warning)),
    picture(study.picture, ofBuilding ? text.viewPicture(measures, stand, seen) : text.studyPicture(measures, messages.studyStands[study.stand] ?? study.stand, study.stand === "none"),
            scale(text.inUnit(measures, view.unit), valueColourOf(study), formattedNumber(study.range[0]), formattedNumber(study.range[1]))),
    ...(view.rows.length === 0 ? [] : [table(header, view.rows.map((row) => [
      viewCaseName(row.case), formattedNumber(row.mean), formattedNumber(row.lowestTenth), ...(comparison === null ? [] : [finePercent(row.lost)]), ...(target === null ? [] : [finePercent(row.shareAtTarget)])]),
      { caption: ofBuilding ? text.viewPicture(measures, stand, seen) : text.viewCasesTable(measures, seen) })]),
    ...(comparison === null ? [] : [paragraph(text.viewReductionNote[comparison])]),
    ...(cases.length === 0 || view.features.length === 0 ? [] : [table([messages.viewFeatureColumn, ...cases.map((each) => text.inUnit(viewCaseName(each.case), view.unit))], view.features.map((feature) =>
      [feature.name, ...cases.map(({ column }) => { const mean = feature.means?.[column]; return mean == null ? NONE : formattedNumber(mean); })]), { caption: text.viewFeaturesTable(measures) })]),
    ...viewSurfaceNotesOf(view).map((note) => paragraph(note)),
    ...orientationFigures(study, study.surfacesByOrientation, view.unit, text.surfacesByOrientation, { compared: text.emptySite, reduction: text.reduction }),
    ...orientationFigures(study, study.buildingByOrientation, view.unit, text.facesOf(stand), null),
  ];
}

function studyPart(study: ReportStudy, index: number): string[] {
  const { card, view, target, cases } = study;
  const building = card?.building?.statistics;
  const measured = listed(study.measuredOn);
  const unit = card?.unit ?? view?.unit ?? null;
  const head = [
    heading(3, `${index + 1}. ${study.name}`),
    study.state === "out_of_date" && unit !== null ? notice(text.outOfDate) : "",
    facts([
      [text.quantity, unit === null ? study.measures : text.inUnit(study.measures, unit)],
      ...rowIf(study.measuredOn.length > 0, text.measuredOn, () => (study.area > 0 ? text.withArea(measured, square(study.area)) : measured)),
      ...rowIf(view?.from === "building", text.measuredOn, () => text.ownFaces(standName(study.stand))),
      ...rowIf(view !== null, text.viewFrom, () => viewpointLineOf(view!)),
      ...rowIf(study.areaUnderBuilding > 0, text.leftOut, () => text.withArea(text.groundUnderBuildings, square(study.areaUnderBuilding))),
      ...rowIf(study.areaUnsuitable > 0 && view !== null, text.leftOut, () => unsuitableLine(view!, study.areaUnsuitable)),
      ...rowIf(view?.belowHorizonOpen === true, text.belowHorizon, () => text.belowHorizonOpen),
      [text.builtOnSite, messages.studyStands[study.stand] ?? study.stand],
      ...rowIf(study.period !== null, text.period, () => study.period!),
      ...rowIf(target !== null && unit !== null, text.target, () => withUnit(formattedNumber(target!), unit!)),
      ...rowIf(card !== null && card.sunDayStep > 1, text.counted, () => messages.resultQuick(card!.sunDayStep)),
      ...rowIf(view !== null && view.method !== null, text.rules, () => text.rulesPlace(messages.viewMethodTitle)),
    ]),
  ];
  if (view !== null && (view.rows.length > 0 || view.facesAwayShare > 0 || view.unsuitableShare > 0)) return [...head, ...viewPart(study, view)];
  if (card === null || study.state === "not_run" || study.state === "refused" || (cases.length === 0 && building == null)) return [...head, paragraph(text.noResult)];
  const buildingFaces = text.facesOf(standName(study.stand));
  // The empty site is what the others are compared with
  const row = (stand: string, statistics: StudyStatistics): string[] => [
    messages.studyStands[stand] ?? stand, formattedNumber(statistics.mean), formattedNumber(statistics.lowestTenth), stand === "none" ? NONE : finePercent(reductionOf(statistics.keptShare)),
    ...(target === null ? [] : [finePercent(statistics.shareAtTarget)])];
  return [
    ...head,
    picture(study.picture, text.studyPicture(study.measures, messages.studyStands[study.stand] ?? study.stand, study.stand === "none"),
            scale(text.inUnit(study.measures, card.unit), valueColourOf(study), formattedNumber(study.range[0]), formattedNumber(study.range[1]))),
    cases.length === 0 ? "" : table([text.caseColumn, text.inUnit(text.mean, card.unit), text.inUnit(text.lowestTenth, card.unit), text.reduction, ...(target === null ? [] : [text.atTarget])],
                                    cases.map((each) => row(each.stand, each.statistics)), { caption: text.casesTable(study.measures) }),
    ...orientationFigures(study, study.surfacesByOrientation, card.unit, text.surfacesByOrientation, { compared: text.emptySite, reduction: text.reduction }),
    ...orientationFigures(study, study.buildingByOrientation, card.unit, buildingFaces, { compared: text.withoutOwnShade, reduction: text.selfShading }),
  ];
}

const studiesPart = (input: ProjectReportInput) =>
  (input.studies.length === 0 ? [] : [heading(2, text.studiesHeading), paragraph(input.studies.some(({ view }) => view !== null) ? text.studiesLeadWithViews : text.studiesLead), ...input.studies.flatMap(studyPart)]);

/** The rules and tolerances of the view studies in one table: each value once, with the numbers of the studies it was used in. */
function calculationPart(studies: ReportStudy[]): string[] {
  const rules = new Map<string, Map<string, number[]>>();
  studies.forEach(({ view }, index) => {
    for (const [name, value] of view === null ? [] : viewMethodOf(view)) {
      const values = rules.get(name) ?? new Map<string, number[]>();
      rules.set(name, values.set(value, [...values.get(value) ?? [], index + 1]));
    }
  });
  const rows = [...rules].flatMap(([name, values]) => [...values].map(([value, numbers]) => [name, value, numbers.join(", ")]));
  return rows.length === 0 ? [] : [heading(2, messages.viewMethodTitle), table(text.calculationColumns, rows, { words: true, caption: text.calculationTable })];
}

/** The terms of the report with their definitions: those that this report uses, and no others. */
function termsPart(input: ProjectReportInput): string[] {
  const { studies, develop } = input;
  const run = input.criteria.filter((criterion) => criterion.on && criterion.result?.carving != null);
  const hasMassing = input.stages.massing !== "missing" && develop !== null;
  const shown = studies.filter(({ card, view }) => card !== null || view !== null), views = shown.flatMap(({ view }) => (view === null ? [] : [view]));
  const solar = shown.filter(({ card }) => card !== null);
  const compared = solar.some(({ cases }) => cases.length > 0) || views.some((view) => viewComparisonOf(view) !== null);
  const { terms } = text, voxel = input.voxelSize;
  const metrics = new Map(shown.flatMap(({ metric, measures }): [string, string][] => (Object.hasOwn(text.metricDefinitions, metric) ? [[measures, text.metricDefinitions[metric]]] : [])));
  const defined: [string, string][] = [
    ...(run.length > 0 && voxel !== null ? [terms.voxel(withUnit(formattedNumber(voxel), units.metres))] : []),
    ...(run.some(({ scores }) => scores !== null) ? [terms.cutoff] : []),
    ...(run.some(({ changedSettings }) => changedSettings.some(([label]) => label === settingView("balance_temperature", "benefit").label)) ? [terms.balanceTemperature] : []),
    ...(run.some(({ result }) => result!.carving!.performance != null) ? [terms.performance] : []),
    ...(run.some(({ modeKey }) => modeKey === "view") ? [terms.viewKept] : []),
    ...(hasMassing ? [terms.far, ...(input.keySettings.some(([label]) => label === settingView("min_plate_dimension", "").label) ? [terms.gridModule] : []), terms.footprint] : []),
    ...metrics,
    ...(compared ? [terms.emptySite] : []),
    ...(views.some(({ rows }) => rows.some((row) => row.case === "without_context")) ? [terms.withoutNeighbors] : []),
    ...(shown.length > 0 ? [terms.mean, terms.lowestTenth] : []),
    ...(compared ? [terms.reduction] : []),
    ...(solar.some(({ buildingByOrientation }) => buildingByOrientation.length > 1) ? [terms.selfShading] : []),
  ];
  return defined.length === 0 ? [] : [heading(2, text.termsHeading), table(text.termColumns, defined, { words: true })];
}

/** The project report as one HTML document. */
export function projectReport(input: ProjectReportInput): string {
  const joined = (parts: string[]) => parts.filter((part) => part !== "").join("\n");
  const { html, contents } = withContents(numbered(joined([
    ...inputPart(input), ...envelopePart(input), ...massingPart(input), ...studiesPart(input), ...calculationPart(input.studies), ...termsPart(input)])));
  const start = joined([
    heading(1, input.projectName),
    `<p class="about">${escapeHtml(text.written(dateText(input.written), input.version))}</p>`,
    input.runInProgress ? notice(text.runInProgress) : "",
    frontHeading(text.contents), contents,
  ]);
  return ["<!DOCTYPE html>", `<html lang="en">`, "<head>", `<meta charset="utf-8">`, `<meta name="viewport" content="width=device-width, initial-scale=1">`,
          `<title>${escapeHtml(text.title(input.projectName))}</title>`, `<style>${REPORT_STYLE}${pageStyle(input.projectName)}</style>`, "</head>", "<body>", "<main>",
          start, html, "</main>", "</body>", "</html>", ""].join("\n");
}
