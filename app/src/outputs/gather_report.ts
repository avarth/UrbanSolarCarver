// What the project report is written from, gathered when it is opened: the project as stored now, the run summary, each criterion's
// scores and sky, each study with the figures of its result card, the pictures of the 3D view, and the version. A part that cannot be
// read or drawn is left empty rather than keeping the report from being written; only the project itself is needed.
import type { CriterionEntry, ProjectDetail, RunSummary, SkyDome, StudiesReply } from "../api_client/client";
import { histogramBins } from "../criteria/score_histogram";
import type { DevelopReport } from "../develop/develop_figures";
import { messages } from "../messages";
import { plainModeName } from "../modes";
import { periodFromSettings, periodInWords, type AnalysisPeriodField } from "../settings_form/analysis_period";
import { ANALYSIS_PERIOD_FIELDS } from "../settings_form/presentation";
import { studyCardOf } from "../simulate/study_card";
import { featuresPickedBy } from "../simulate/study_features";
import { viewStudyCardOf, withFeatureNames } from "../simulate/view_study_card";
import { standOf } from "../simulate/use_study_view";
import type { PipelineStage, StageState } from "../stages";
import type { ScorePoints } from "../viewer/score_points_decoder";
import { columnOf, countedPoints, highestOf, percentile, statisticsOf, STUDY_STANDS, valuesAt, type StudyStand } from "../viewer/study_values";
import { INSIDE_NEIGHBOR, type StudyValues } from "../viewer/study_values_decoder";
import { seenWith, UNSUITABLE } from "../viewer/viewpoint";
import type { CriterionWords } from "./criterion_wording";
import type { ProjectReportInput, ReportCriterion, ReportStudy } from "./project_report";
import { patchArea, valuesByOrientation } from "./orientations";
import type { ReportPainter } from "./report_pictures";

/** Where each part comes from; each may fail. */
export interface ReportSources {
  project: () => Promise<ProjectDetail>;
  summary: () => Promise<RunSummary | null>;
  studies: () => Promise<StudiesReply>;
  studyValues: (studyId: string) => Promise<StudyValues>;
  scorePoints: (criterionId: string) => Promise<ScorePoints>;
  sky: (criterionId: string) => Promise<SkyDome | null>;
  version: () => Promise<string>;
}

/** What the page knows already: the stages, a run in progress, the Develop figures, the drawn sites, north, and how a criterion's
 *  period and carving rule read on its card. */
export interface ReportContext {
  stages: Record<PipelineStage, StageState>;
  runInProgress: boolean;
  develop: DevelopReport | null;
  /** The drawn sites with each one's area and max height; null for a mesh maximum volume. */
  drawnSites: { name: string; height: number; area: number }[] | null;
  massingFloors: number | null;
  /** The settings the Input data part lists, as label and value. */
  keySettings: [string, string][];
  surroundingsBlock: boolean | null;
  voxelSize: number | null;
  north: number;
  written: Date;
  /** *pickedNames*: what a view criterion keeps in view (its target sets or distant features), as its card names them. */
  word: (entry: CriterionEntry, pickedNames: readonly string[]) => CriterionWords;
  scoreUnitOf: (mode: string) => string;
  /** The names of the distant features by id; absent: none. */
  viewFeatureNames?: ReadonlyMap<number, string>;
  /** The distant features the input picture draws, with their colours. */
  drawnFeatures?: readonly { name: string; colour: string }[];
  /** Draws the pictures; null where the browser draws no 3D. */
  painter: ReportPainter | null;
}

const SCORE_COLUMNS = 36;

const orNull = async <Value>(read: () => Promise<Value>): Promise<Value | null> => {
  try { return await read(); } catch { return null; }
};
const drawnOrNull = <Picture>(draw: () => Picture | null): Picture | null => {
  try {
    return draw();
  } catch (error) {
    console.error(error);       // a fault of the drawing: the report goes on without the picture
    return null;
  }
};

const namesOf = (files: { name: string; shown_name?: string | null }[] | undefined) => (files ?? []).map((file) => file.shown_name ?? file.name);

/** The volume (m³) in each step of a criterion's compared scores, kept and carved. */
function scoresOf(points: ScorePoints | null, cutoff: number, mode: string): ReportCriterion["scores"] {
  // A view criterion's rules are no cutoff on the scores, so its panel draws no histogram either
  if (points === null || points.comparedScores === null || points.kept === null || mode === "view") return null;
  const volume = points.header.voxel_size ** 3 * points.header.thinning_step;
  return { unit: points.header.score_unit, cutoff, bins: histogramBins(points.comparedScores, points.kept, SCORE_COLUMNS)
    .map(({ lower, upper, keptCount, carvedCount }) => ({ lower, upper, parts: [keptCount * volume, carvedCount * volume] })) };
}

const sorted = (values: Float32Array) => Float32Array.from(values).sort();

/** The values off the study's building (the surfaces it is measured on, without the ground the building stands on and a view study's points without a figure) in each case simulated: the empty site, the maximum volume, and
 *  what the study stands on the site; and the same surfaces and the building's own by the way they face. */
function casesOfStudy(values: StudyValues, stand: StudyStand, target: number | null, northDegrees: number): Pick<ReportStudy, "cases" | "area" | "areaUnderBuilding" | "areaUnsuitable" | "surfacesByOrientation" | "buildingByOrientation"> {
  const { header: { point_count: all, geometry_point_count: onBuilding }, quads, leftOut } = values;
  const split = all - (stand === "none" ? 0 : onBuilding ?? 0);
  const column = (each: StudyStand) => values.values[columnOf(each)] as Float32Array | undefined;
  const counted = countedPoints(values.covered, split, leftOut), onFaces = countedPoints(undefined, all, leftOut).filter((point) => point >= split);
  // The surfaces that do not suit the viewpoint or face no chosen feature are left out of the figures too, but they are not under a building
  const underBuilding = countedPoints(undefined, split).filter((point) => values.covered?.[point] === 1 || leftOut?.[point] === INSIDE_NEIGHBOR);
  const area = patchArea(quads, counted);
  const open = column("none"), shown = column(stand);
  const byOrientation = (points: Uint32Array) => (shown === undefined ? [] : valuesByOrientation(quads, shown, open, points, northDegrees));
  return {
    cases: counted.length === 0 ? [] : STUDY_STANDS.filter((each) => each === "none" || each === "max_volume" || each === stand).flatMap((each) => {
      const held = column(each);
      return held === undefined ? [] : [{ stand: each, statistics: statisticsOf(valuesAt(held, counted), target, open === undefined ? undefined : valuesAt(open, counted)) }];
    }),
    area, areaUnderBuilding: patchArea(quads, underBuilding),
    areaUnsuitable: patchArea(quads, countedPoints(undefined, all).filter((point) => leftOut?.[point] === UNSUITABLE)),
    surfacesByOrientation: byOrientation(counted), buildingByOrientation: byOrientation(onFaces),
  };
}

/** The ends of the picture's colours, as the Simulate view sets them: from the target (or 0) to the saved high end, or the 99th percentile. */
function colourRangeOf(values: StudyValues, stand: StudyStand, target: number | null, savedHigh: number | null): [number, number] {
  const column = values.values[columnOf(stand)] ?? new Float32Array(0), low = target ?? 0;
  const shown = values.leftOut === undefined ? column : valuesAt(column, countedPoints(undefined, column.length, values.leftOut));
  if (savedHigh !== null && savedHigh > low) return [low, savedHigh];
  const high = shown.length === 0 ? 0 : percentile(sorted(shown), 0.99);
  return [low, high > low ? high : Math.max(highestOf(shown), low)];
}

export async function gatherReportInput(sources: ReportSources, context: ReportContext): Promise<ProjectReportInput> {
  const { painter } = context;
  const project = await sources.project();
  const [summary, studies, version] = await Promise.all([orNull(sources.summary), orNull(sources.studies), orNull(sources.version)]);
  const shownNames = new Map((project.inputs.test_surfaces ?? []).map((file) => [file.name, file.shown_name ?? file.name]));
  const shownNamesOf = (files: readonly string[] | undefined) => (files ?? []).map((file) => shownNames.get(file) ?? file);
  const pickedNamesOf = (entry: CriterionEntry): string[] => {
    if (entry.settings?.mode !== "view") return [];
    if (entry.view_look_at === "targets") return shownNamesOf(entry.view_target_files);
    return (entry.view_feature_ids ?? []).flatMap((id) => { const name = context.viewFeatureNames?.get(id); return name === undefined ? [] : [name]; });
  };

  // One criterion, then one study at a time: each may hold a million points, let go before the next is read
  const criteria: ReportCriterion[] = [];
  for (const entry of project.criteria ?? []) {
    const mode = String(entry.settings?.mode ?? "");
    const result = summary?.criteria?.find((each) => each.id === entry.id) ?? null;
    const carving = entry.bypassed ? null : result?.carving ?? null;
    const [points, sky] = carving === null ? [null, null] : await Promise.all([orNull(() => sources.scorePoints(entry.id)), orNull(() => sources.sky(entry.id))]);
    criteria.push({
      id: entry.id, name: entry.name, colour: entry.colour, on: !entry.bypassed, mode: plainModeName(mode), modeKey: mode,
      protects: shownNamesOf(entry.test_surface_files), ...context.word(entry, pickedNamesOf(entry)), result,
      outOfDate: Object.values(project.criterion_status?.[entry.id] ?? {}).includes("out_of_date"),
      scores: carving === null ? null : scoresOf(points, carving.threshold_value, mode), sky,
      picture: painter === null || points === null || carving === null ? null : drawnOrNull(() => painter.kept(points, carving)),
      scoreUnit: points?.header.score_unit ?? context.scoreUnitOf(mode),
    });
  }

  const reportStudies: ReportStudy[] = [];
  for (const { entry, state } of studies?.studies ?? []) {
    const metric = studies!.metrics.find((each) => each.name === entry.metric);
    const target = entry.target != null && entry.target > 0 ? entry.target : null;        // at 0 every surface is at the target
    const ofViews = entry.view_from != null;
    const result = state === "current" || state === "out_of_date" ? await orNull(() => sources.studyValues(entry.id)) : null;
    const seen = result === null || !ofViews ? null : seenWith(result, entry.settings), values = ofViews ? seen : result;
    const stand: StudyStand = STUDY_STANDS.find((each) => each === values?.header.geometry) ?? standOf(entry.settings);
    const period = periodFromSettings(Object.fromEntries(ANALYSIS_PERIOD_FIELDS.map((name) => [name, entry.settings?.[name] ?? null])) as Record<AnalysisPeriodField, number | null>);
    const range: [number, number] = values === null ? [0, 0] : colourRangeOf(values, stand, target, entry.target_max ?? null);
    const featureNames = state !== "current" ? [] : (featuresPickedBy(entry) ?? []).flatMap((id) => context.viewFeatureNames?.get(id) ?? []);
    const measuredSources = (entry.settings?.surfaces_from ?? []) as string[];
    reportStudies.push({
      name: entry.name, metric: entry.metric, measures: metric?.label ?? entry.metric, state, stand, period: period === null ? null : periodInWords(period), target, range,
      measuredOn: [...measuredSources.map((source) => (source === "ground" ? messages.studyGroundMeasured(values?.header.ground_on_terrain === true)
                                                                          : messages.studySurfacesFrom[source] ?? source)), ...shownNamesOf(entry.test_surface_files)],
      card: values === null || ofViews ? null : studyCardOf(values, stand, target, context.north),
      view: seen === null ? null : withFeatureNames(viewStudyCardOf(seen, stand, target, context.north), featureNames),
      ...(values === null ? { cases: [], area: 0, areaUnderBuilding: 0, areaUnsuitable: 0, surfacesByOrientation: [], buildingByOrientation: [] } : casesOfStudy(values, stand, target, context.north)),
      picture: painter === null || values === null ? null : drawnOrNull(() => painter.study(values, stand, range)),
    });
  }

  const location = project.site_location;
  const colours = new Map(criteria.map(({ id, colour }) => [id, colour]));
  return {
    projectName: project.name, written: context.written, version: version ?? "", runInProgress: context.runInProgress, stages: context.stages, summary,
    location: { latitude: location?.latitude ?? null, longitude: location?.longitude ?? null, nearCity: location?.nearest_city ?? null, weatherFile: project.inputs.weather?.[0]?.name ?? null,
                weatherPlace: project.weather_location },
    north: context.north, voxelSize: context.voxelSize, keySettings: context.keySettings,
    site: { maxVolumeFiles: namesOf(project.inputs.max_volume), drawnSites: context.drawnSites, contextFiles: namesOf(project.inputs.context), terrainFiles: namesOf(project.inputs.terrain),
            distantFeatures: [...context.viewFeatureNames?.values() ?? []], drawnFeatures: [...context.drawnFeatures ?? []],
            testSurfaceFiles: namesOf(project.inputs.test_surfaces) },
    massingFloors: context.massingFloors, surroundingsBlock: context.surroundingsBlock, criteria, develop: context.develop, studies: reportStudies,
    pictures: painter === null ? { site: null, testSurfaceSets: [], envelope: null, carvedByCriterion: null, massing: null } : {
      site: drawnOrNull(painter.site),
      testSurfaceSets: drawnOrNull(painter.testSurfaceSets) ?? [],
      envelope: context.stages.exporting === "missing" ? null : drawnOrNull(painter.envelope),
      carvedByCriterion: drawnOrNull(() => painter.carvedByCriterion(colours)),
      massing: context.stages.massing === "missing" ? null : drawnOrNull(painter.massing),
    },
  };
}
