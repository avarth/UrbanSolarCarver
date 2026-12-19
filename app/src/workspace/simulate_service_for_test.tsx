// A fake service of a project with studies (the Simulate workspace), and the project opened against it in Simulate, with the
// queries of the studies panel: shared by ProjectWorkspace.simulate.test.tsx and .picked_surfaces.test.tsx. Each test file mocks ../viewer/scene with
// FakeViewerScene itself and calls startWorkspaceTest and endWorkspaceTest. Its replies are typed with the service's types (json<Reply>).
import { act } from "react";
import type { CriterionEntry, InputFileInfo, MetricInfo, SkyDome, StartRunReply, StudiesReply, StudyEntry, StudyWithState } from "../api_client/client";
import type { components } from "../api_client/generated_types";
import { ChainService, CURRENT, FACADES, OUT_OF_DATE, openChainWith, type CriterionStages } from "./chain_service_for_test";
import { buttonIn, container, json, NO_LOCATION, settle, switchMode } from "./project_workspace_for_test";
import type { PipelineStage, StageState } from "../stages";

type ErrorDetailReply = components["schemas"]["ErrorDetailReply"];
type MissingInputsReply = components["schemas"]["MissingInputsReply"];

const PERIOD = { start_month: 12, start_day: 21, start_hour: 10, end_month: 12, end_day: 21, end_hour: 14, time_basis: "standard" };

/** The metrics as the service lists them, every one available; SimulateService marks those that need a weather file unavailable without one. */
export const METRICS: MetricInfo[] = [
  { group: "sun", name: "sun_hours", label: "Sun hours", unit: "h", needs_epw: true, sun_position_only: true, available: true, default_settings: PERIOD },
  { group: "sun", name: "solar_energy", label: "Solar energy", unit: "kWh/m²", needs_epw: true, sun_position_only: false, available: true, default_settings: PERIOD },
  { group: "sun", name: "useful_solar_energy", criterion_label: "Solar heating", label: "Useful solar gains", unit: "kWh/m²", needs_epw: true, sun_position_only: false, available: true,
    default_settings: { ...PERIOD, balance_temperature: 15, balance_offset: 2, include_harm: false } },
  { group: "sky", name: "sky_component", criterion_label: "Daylight", label: "Overcast sky component", unit: "%", needs_epw: false, sun_position_only: false, available: true, default_settings: {} },
  { group: "sky", name: "cooling_sky", criterion_label: "Night cooling", label: "Cooling sky", unit: "%", needs_epw: false, sun_position_only: false, available: true, default_settings: { dew_point_celsius: 10, bliss_k: 1.8 } },
  { group: "sky", name: "sky_view", label: "Sky view factor", unit: "%", needs_epw: false, sun_position_only: false, available: true, default_settings: {} },
  { group: "view", name: "view_band", label: "Open view, 30° band", ladybug_name: "Horizontal 30-Degree Offset", unit: "%", needs_epw: false, sun_position_only: false, available: true, default_settings: {} },
  { group: "view", name: "view_sphere", label: "Open view, all directions", unit: "%", needs_epw: false, sun_position_only: false, available: true, default_settings: {} },
  { group: "view", name: "view_features", label: "Distant features in view", unit: "%", needs_epw: false, sun_position_only: false, available: true, default_settings: { view_feature_ids: [] } },
];
const METRIC_OF_MODE: Record<string, string> = { "time-based": "sun_hours", daylight: "sky_component" };
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** The name the service gives a study until the user names it: the metric's label, then the period when the metric has one. */
export function defaultStudyName(metric: string, settings: Record<string, unknown>): string {
  const label = METRICS.find((info) => info.name === metric)!.label;
  if (settings.start_month === undefined) return label;
  const start = `${String(settings.start_day)} ${MONTHS[Number(settings.start_month) - 1]}`;
  const end = `${String(settings.end_day)} ${MONTHS[Number(settings.end_month) - 1]}`;
  return `${label}, ${start === end ? end : `${start} to ${end}`}`;
}

export function study(id: string, metric: string, files: string[], state: StudyWithState["state"] = "not_run", reason: string | null = null,
                      settings: Record<string, unknown> = METRICS.find((info) => info.name === metric)!.default_settings): StudyWithState {
  return { entry: { id, name: defaultStudyName(metric, settings), named_by_user: false, colour: "#4477aa", metric, settings, target: null, test_surface_files: files },
           state, reason, geometries: [] };
}

/**
 * The service of a project with studies: it keeps each study with its state, answers the studies routes (list, add from a metric or
 * like a criterion, change, duplicate, delete, order, the upload, use and removal of test surface files) and starts a simulation (POST simulate,
 * whose events the test sends); every other request goes to ChainService.
 */
export class SimulateService extends ChainService {
  studies: StudyWithState[] = [];
  /** The project has a weather file: the metrics that need one are available. */
  hasWeatherFile = true;
  /** The project has a typed location (and no weather file, when hasWeatherFile is false): the metrics that read only the sun's position are available. */
  hasTypedLocation = false;
  /** The project's surroundings and terrain files, as the opened project lists them (none by default). */
  surroundingsFiles: InputFileInfo[] = [];
  terrainFiles: InputFileInfo[] = [];
  /** The status and body a request to simulate is refused with; null: it starts. */
  simulateRefusal: { status: number; body: ErrorDetailReply | MissingInputsReply } | null = null;
  /** Counts the simulations started. */
  simulationsStarted = 0;
  /** The body of every PATCH studies/{id}, with the id. */
  readonly studyPatches: { id: string; body: Record<string, unknown> }[] = [];
  /** The stored files an upload replaced (the name of a stored file with other content). */
  readonly replacedFiles: string[] = [];
  /** The reason an uploaded test surface file is refused with (422); null: it is taken. */
  uploadRefusal: string | null = null;
  /** GET studies/{id}/values: the packed values of each study's last result; a study without them has none (404). */
  valuesOf: Record<string, ArrayBuffer> = {};
  /** GET studies/{id}/values?points_key=...: the reply without patches, when a study has one; else valuesOf answers. */
  leanValuesOf: Record<string, ArrayBuffer> = {};
  /** The points_key each GET studies/{id}/values sent, null for none. */
  readonly valuesKeysSent: (string | null)[] = [];
  /** GET studies/{id}/sky-patches: the sky dome of each study's last result; a result without one answers null. */
  skyDomeOf: Record<string, SkyDome> = {};
  /** The status GET studies/{id}/sky-patches fails with; null: it answers. */
  studySkyPatchesFailWith: number | null = null;

  constructor(entries: CriterionEntry[], criterionStages: Record<string, CriterionStages>) {
    super(entries, criterionStages);
    const answerOfChain = this.answer;
    this.answer = (address, init) => this.answerOfStudies(address, init, answerOfChain);
  }

  private async answerOfStudies(address: string, init: RequestInit | undefined, answerOfChain: ChainService["answer"]): Promise<Response> {
    const method = init?.method ?? "GET";
    const path = address.replace("/api/projects/p", "").split("?")[0];
    if (path === "/simulate" && method === "POST") {
      this.requests.push(`${method} ${path}`);
      if (this.simulateRefusal !== null) return json<ErrorDetailReply | MissingInputsReply>(this.simulateRefusal.body, this.simulateRefusal.status);
      this.simulationsStarted += 1;
      return json<StartRunReply>({ status: "started", run_id: `s${this.simulationsStarted}`, stages: ["simulate"], criterion_stages: {} });
    }
    if (!path.startsWith("/studies")) return answerOfChain(address, init);
    this.requests.push(`${method} ${path}`);
    const body = typeof init?.body === "string" ? JSON.parse(init.body) as Record<string, unknown> : {};
    if (method === "GET" && path === "/studies") {
      const available = (info: MetricInfo) => this.hasWeatherFile || !info.needs_epw || (this.hasTypedLocation && info.sun_position_only);
      return json<StudiesReply>({ studies: this.studies, metrics: METRICS.map((info) => ({ ...info, available: available(info) })) });
    }
    if (method === "POST" && path === "/studies") {
      const id = String(Math.max(0, ...this.studies.map((each) => Number(each.entry.id))) + 1);
      const criterion = this.entries.find((entry) => entry.id === body.from_criterion);
      if (typeof body.view_from === "string") {
        const view = study(id, "view_band", [], "not_run", null, body.view_from === "building" ? { geometry: "max_volume", sample_geometry: true } : {});
        this.studies = [...this.studies, { ...view, entry: { ...view.entry, view_from: body.view_from as "surfaces" | "building" } }];
        return json<StudyEntry>(this.studies.at(-1)!.entry);
      }
      const metric = criterion === undefined ? String(body.metric) : METRIC_OF_MODE[String(criterion.settings!.mode)];
      const defaults = METRICS.find((info) => info.name === metric)!.default_settings;
      const settings = criterion === undefined ? defaults
        : Object.fromEntries(Object.entries(defaults).map(([key, value]) => [key, criterion.settings![key] ?? value]));
      const files = [...(criterion?.test_surface_files ?? [])];
      const added = files.length === 0 ? study(id, metric, files, "refused", "Add study surfaces", settings) : study(id, metric, files, "not_run", null, settings);
      this.studies = [...this.studies, added];
      return json<StudyEntry>(added.entry);
    }
    const [, , id, part, fileName] = path.split("/");
    const found = this.studies.find((each) => each.entry.id === id);
    if (found === undefined) return json<ErrorDetailReply>({ detail: `There is no study '${id}'.` }, 404);
    const replace = (entry: StudyEntry, state: StudyWithState["state"] = found.state === "current" ? "out_of_date" : found.state) => {
      this.studies = this.studies.map((each) => (each.entry.id === id ? { ...each, entry, state } : each));
      return json<StudyEntry>(entry);
    };
    if (method === "GET" && part === "values") {
      const sentKey = new URLSearchParams(address.split("?")[1] ?? "").get("points_key");
      this.valuesKeysSent.push(sentKey);
      if (sentKey !== null && this.leanValuesOf[id] !== undefined) return new Response(this.leanValuesOf[id]);
      const values = this.valuesOf[id];
      return values === undefined ? json<ErrorDetailReply>({ detail: `The study '${id}' has no result yet.` }, 404) : new Response(values);
    }
    if (method === "GET" && part === "sky-patches") {
      if (this.studySkyPatchesFailWith !== null) return json<ErrorDetailReply>({ detail: "Failed" }, this.studySkyPatchesFailWith);
      return json<SkyDome | null>(this.skyDomeOf[id] ?? null);
    }
    if (method === "PATCH" && part === undefined && Object.keys(body).length === 1 && "target" in body) {
      this.studyPatches.push({ id, body });
      return replace({ ...found.entry, target: body.target as number | null }, found.state);       // the target changes no result
    }
    if (method === "PATCH" && part === undefined) {
      this.studyPatches.push({ id, body });
      if (body.name === "") return json<ErrorDetailReply>({ detail: "A study needs a name." }, 422);
      const metric = typeof body.metric === "string" ? body.metric : found.entry.metric;
      const start = metric === found.entry.metric ? found.entry.settings! : METRICS.find((info) => info.name === metric)!.default_settings;
      const settings = { ...start, ...(body.values as Record<string, unknown> | undefined) };
      const named = typeof body.name === "string";
      return replace({ ...found.entry, metric, settings, name: named ? String(body.name) : found.entry.named_by_user ? found.entry.name : defaultStudyName(metric, settings),
                       named_by_user: named || found.entry.named_by_user });
    }
    if (method === "POST" && part === "duplicate") {
      const copyId = String(Math.max(0, ...this.studies.map((each) => Number(each.entry.id))) + 1);
      const copy: StudyWithState = { ...found, entry: { ...found.entry, id: copyId, name: `${found.entry.name} copy`, named_by_user: true }, state: "not_run" };
      this.studies = [...this.studies, copy];
      return json<StudyEntry>(copy.entry);
    }
    if (method === "DELETE" && part === undefined) {
      this.studies = this.studies.filter((each) => each.entry.id !== id);
      return new Response(null, { status: 204 });
    }
    const files = found.entry.test_surface_files ?? [];
    if (method === "POST" && part === "test-surfaces") {
      if (this.uploadRefusal !== null) return json<ErrorDetailReply>({ detail: this.uploadRefusal }, 422);
      const uploaded = ((init!.body as FormData).get("file") as File).name;
      if (this.storedTestSurfaces.some((file) => file.name === uploaded)) {
        // The same name with other content replaces the stored file: everything that lists it is out of date.
        this.replacedFiles.push(uploaded);
        for (const user of this.entries.filter((candidate) => candidate.test_surface_files?.includes(uploaded))) this.criterionStages[user.id] = OUT_OF_DATE;
        this.studies = this.studies.map((each) => (each.entry.test_surface_files?.includes(uploaded) && each.state === "current" ? { ...each, state: "out_of_date" } : each));
      } else {
        this.storedTestSurfaces = [...this.storedTestSurfaces, { name: uploaded, triangle_count: 1 }];
      }
      return replace({ ...found.entry, test_surface_files: files.includes(uploaded) ? files : [...files, uploaded] }, found.state === "refused" ? "not_run" : undefined);
    }
    const name = decodeURIComponent(fileName ?? "");
    if (method === "PUT" && part === "test-surfaces") return replace({ ...found.entry, test_surface_files: [...files, name] }, "not_run");
    if (method === "DELETE" && part === "test-surfaces") return replace({ ...found.entry, test_surface_files: files.filter((each) => each !== name) });
    return json<ErrorDetailReply>({ detail: "Not found" }, 404);
  }
}

/** The service of the project opened last (openSimulate). */
export let simulateService: SimulateService;

/**
 * Opens the project "p" of these criteria (each carved) in Simulate; *prepare* sets what the service holds before the page asks
 * (its studies, whether it has a weather file, the run summary); *designStages* are the states of Design's stages besides the
 * carving's (the envelope's "exporting" and the massing's).
 */
export async function openSimulate(entries: CriterionEntry[] = [FACADES], prepare: (service: SimulateService) => void = () => {},
                                   designStages: Partial<Record<PipelineStage, StageState>> = {}) {
  const stages = Object.fromEntries(entries.map((entry) => [entry.id, CURRENT]));
  simulateService = new SimulateService(entries, { ...stages });
  await openChainWith(simulateService, entries, stages, prepare, [], (opened) => {
    simulateService.stages = { ...simulateService.stages, ...designStages };
    const inputs = { ...opened.inputs, context: simulateService.surroundingsFiles, terrain: simulateService.terrainFiles };
    const withStages = { ...opened, inputs, stage_status: { stages: simulateService.stages } };
    if (simulateService.hasWeatherFile) return withStages;
    const location = simulateService.hasTypedLocation
      ? { site_location: { latitude: 40.52, longitude: 22.97, time_zone: 2, source: "typed" as const, time_zone_origin: "typed" as const }, weather_distance_km: null, weather_time_zone: null }
      : NO_LOCATION;
    return { ...withStages, inputs: { ...inputs, weather: [] }, ...location };
  });
  await switchMode("simulate");
  await settle();
}

export const studiesPanel = () => container().querySelector<HTMLElement>(".studies-panel")!;
export const studyRows = () => [...container().querySelectorAll<HTMLElement>(".study-row")];
export const studyNames = () => studyRows().map((row) => row.querySelector(".study-row-name")!.textContent);
export const studyRow = (name: string) => studyRows().find((row) => row.querySelector(".study-row-name")!.textContent === name)!;
export const studyLine = (name: string) => studyRow(name).querySelector(".study-row-line")!.textContent;
export const selectedStudyName = () => container().querySelector('.study-row[aria-current="true"] .study-row-name')?.textContent ?? null;
export const studyPopover = () => container().querySelector<HTMLElement>(".study-popover");
export const addStudyButton = () => buttonIn(studiesPanel(), "Add study");
/** Run under the studies: "Run" with one study, "Run all (2)" with several (the count of those that need a run). */
export const runButton = () => [...studiesPanel().querySelectorAll<HTMLButtonElement>("button")]
  .find((button) => button.textContent === "Run" || button.textContent!.startsWith("Run all"))!;

/** The items of the open Add study menu, with whether each can be chosen. */
export const addStudyMenuItems = () => [...container().querySelectorAll<HTMLButtonElement>('.add-study-menu [role="menuitem"]')]
  .map((item) => ({ label: item.getAttribute("aria-label"), disabled: item.getAttribute("aria-disabled") === "true" }));

const addStudyMenuItem = (label: string) => [...container().querySelectorAll<HTMLButtonElement>('.add-study-menu [role="menuitem"]')].find((item) => item.getAttribute("aria-label") === label)!;

/** Opens the fold of the view studies in the open Add study menu. */
export const openViews = () => act(() => addStudyMenuItem("Views").click());

/** Opens the fold of the criteria in the open Add study menu. */
export const openSameAsCriterion = () => act(() => addStudyMenuItem("Same as a criterion").click());

/** Chooses *label* in the menu of Add study; *fold*: the fold it is in, opened first. */
export async function chooseAddStudy(label: string, fold?: "Views" | "Same as a criterion") {
  act(() => addStudyButton().click());
  if (fold !== undefined) act(() => addStudyMenuItem(fold).click());
  await act(async () => addStudyMenuItem(label).click());
  await settle();
}

/** Opens the settings popover of the study named *name*. */
export async function openStudySettings(name: string) {
  act(() => studyRow(name).querySelector<HTMLButtonElement>(".study-row-settings")!.click());
  await settle();
}
