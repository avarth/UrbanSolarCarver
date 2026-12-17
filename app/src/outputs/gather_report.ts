// What the project report is written from, gathered when it is opened: the project as stored now, the run summary, the studies with
// the figures of their result cards, and the version. A part that cannot be read is left empty (the report says so) rather than
// keeping the report from being written; only the project itself is needed.
import type { CriterionEntry, ProjectDetail, RunSummary, StudiesReply } from "../api_client/client";
import { cardResultLine } from "../criteria/criteria_state";
import type { DevelopReport } from "../develop/develop_figures";
import { plainModeName } from "../modes";
import { studyCardOf } from "../simulate/study_card";
import { standOf } from "../simulate/use_study_view";
import type { PipelineStage, StageState } from "../stages";
import { STUDY_STANDS, type StudyStand } from "../viewer/study_values";
import type { StudyValues } from "../viewer/study_values_decoder";
import type { ProjectReportInput, ReportStudy } from "./project_report";

/** Where each part comes from; each may fail. */
export interface ReportSources {
  project: () => Promise<ProjectDetail>;
  summary: () => Promise<RunSummary | null>;
  studies: () => Promise<StudiesReply>;
  studyValues: (studyId: string) => Promise<StudyValues>;
  version: () => Promise<string>;
}

/** What the page knows already: the stages, a run in progress, the Develop figures, the drawn sites, north, and how a criterion's
 *  period and carving rule read on its card. */
export interface ReportContext {
  stages: Record<PipelineStage, StageState>;
  runInProgress: boolean;
  develop: DevelopReport | null;
  drawnSites: number | null;
  north: number;
  written: Date;
  word: (entry: CriterionEntry) => { settingsLine: string | null; ruleLine: string };
  sharedSettings: [string, string][];
}

const orNull = async <Value>(read: () => Promise<Value>): Promise<Value | null> => {
  try { return await read(); } catch { return null; }
};

const namesOf = (files: { name: string; shown_name?: string | null }[] | undefined) => (files ?? []).map((file) => file.shown_name ?? file.name);

export async function gatherReportInput(sources: ReportSources, context: ReportContext): Promise<ProjectReportInput> {
  const project = await sources.project();
  const [summary, studies, version] = await Promise.all([orNull(sources.summary), orNull(sources.studies), orNull(sources.version)]);
  const reportStudies: ReportStudy[] = [];
  for (const { entry, state } of studies?.studies ?? []) {
    const metric = studies!.metrics.find((each) => each.name === entry.metric);
    const hasResult = state === "current" || state === "out_of_date";
    const values = hasResult ? await orNull(() => sources.studyValues(entry.id)) : null;
    const resultStand = STUDY_STANDS.find((stand) => stand === values?.header.geometry);
    const stand: StudyStand = resultStand ?? standOf(entry.settings);
    reportStudies.push({ name: entry.name, measures: metric?.label ?? entry.metric, state, stand,
                         card: values === null ? null : studyCardOf(values, stand, entry.target ?? null, context.north) });
  }
  const location = project.site_location;
  return {
    projectName: project.name, written: context.written, version: version ?? "", runInProgress: context.runInProgress,
    stages: context.stages, summary,
    location: { latitude: location?.latitude ?? null, longitude: location?.longitude ?? null, weatherFile: project.inputs.weather?.[0]?.name ?? null,
                weatherPlace: project.weather_location },
    north: context.north,
    site: { maxVolumeFiles: namesOf(project.inputs.max_volume), drawnSites: context.drawnSites, contextFiles: namesOf(project.inputs.context),
            testSurfaceFiles: namesOf(project.inputs.test_surfaces) },
    sharedSettings: context.sharedSettings,
    criteria: (project.criteria ?? []).map((entry) => {
      const status = project.criterion_status?.[entry.id] ?? {};
      const carving = summary?.criteria?.find((each) => each.id === entry.id);
      return { name: entry.name, on: !entry.bypassed, mode: plainModeName(String(entry.settings?.mode ?? "")), protects: entry.test_surface_files ?? [],
               ...context.word(entry), resultLine: carving === undefined ? null : cardResultLine(carving),
               outOfDate: Object.values(status).includes("out_of_date") };
    }),
    develop: context.develop, studies: reportStudies,
    hasRunReport: context.stages.exporting !== "missing" || context.stages.massing !== "missing",
  };
}
