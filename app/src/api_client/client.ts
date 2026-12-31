// Typed access to the local service: one function per route, each sending the launch token in X-USC-Token.
// The shapes come from generated_types.ts (npm run api-types), which is made from the service's own OpenAPI document.
import { messages } from "../messages";
import type { components } from "./generated_types";

type Schemas = components["schemas"];
export type HealthReply = Schemas["HealthReply"];
export type ModeInfo = Schemas["ModeInfo"];
export type ExampleInfo = Schemas["ExampleInfo"];
export type ProjectSummary = Schemas["ProjectSummary"];
export type ProjectDetail = Schemas["ProjectDetail"];
export type InputFilesReply = Schemas["InputFilesReply"];
export type SiteLocationReply = Schemas["SiteLocationReply"];
export type RemovedInputsReply = Schemas["RemovedInputsReply"];
export type InputFileInfo = Schemas["InputFileInfo"];
export type SiteJson = Schemas["SiteJson"];
export type ContextBlockJson = Schemas["ContextBlockJson"];
export type ContextBlocksReply = Schemas["ContextBlocksReply"];
export type ViewFeatureJson = Schemas["ViewFeatureJson"];
export type ViewFeaturesReply = Schemas["ViewFeaturesReply"];
export type ViewFeaturesBody = Schemas["ViewFeaturesBody"];
export type ViewTargetPicksRequest = Schemas["ViewTargetPicksRequest"];
export type ViewTargetsResult = Schemas["ViewTargetsResult"];
export type ViewTargetPatches = Schemas["ViewTargetPatches"];
export type ViewTargetsSummary = Schemas["ViewTargetsSummary"];
/** What a Views criterion looks at. */
export type ViewLookAt = ViewTargetPicksRequest["look_at"];
export type SitesReply = Schemas["SitesReply"];
export type OutlinesReply = Schemas["OutlinesReply"];
export type MaxVolumeSource = SitesReply["source"];
export type Heights = Schemas["HeightsJson"];
export type ConfigReply = Schemas["ConfigReply"];
/** One invalid setting; code, settings and values are left out by an error the app makes itself (sharedRefusalShown). */
export type FieldErrorReply = Pick<Schemas["FieldErrorReply"], "field" | "message"> & Partial<Schemas["FieldErrorReply"]>;
export type ConfigErrorReply = Omit<Schemas["ConfigErrorReply"], "field_errors"> & { field_errors: FieldErrorReply[] };
export type GridPlanReply = Schemas["GridPlanReply"];
export type StageStatusReply = Schemas["StageStatusReply"];
export type InputFileChange = Schemas["InputFileChange"];
export type SunPath = Schemas["SunPath"];
export type SunChart = Schemas["SunChart"];
export type SunPositions = Schemas["SunPositions"];
export type SunPosition = Schemas["SunPosition"];
export type ColdPeriodReply = Schemas["ColdPeriodReply"];
export type StartRunReply = Schemas["StartRunReply"];
export type CancelRunReply = Schemas["CancelRunReply"];
export type RunSummary = Schemas["RunSummary"];
export type SkyDome = Schemas["SkyDome"];
export type ViewSquaresResult = Schemas["ViewSquaresResult"];
export type SkippedSurfaces = Schemas["SkippedSurfaces"];
export type ProjectsFolderReply = Schemas["ProjectsFolderReply"];
export type ProjectsFolderChoiceReply = Schemas["ProjectsFolderChoiceReply"];
export type MoveProjectsReply = Schemas["MoveProjectsReply"];
export type CriterionEntry = Schemas["CriterionEntry"];
export type CriterionCarvingSummary = Schemas["CriterionCarvingSummary"];
export type ChainSummary = Schemas["ChainSummary"];
export type ViewKeptSummary = Schemas["ViewKeptSummary"];
export type ViewCurve = Schemas["ViewCurve"];
export type ViewCellsSummary = Schemas["ViewCellsSummary"];
export type PerformanceSummary = Schemas["PerformanceSummary"];
export type PerformanceCurve = Schemas["PerformanceCurve"];
export type CriterionSettingsReply = Schemas["CriterionSettingsReply"];
export type StudiesReply = Schemas["StudiesReply"];
export type StudyWithState = Schemas["StudyWithState"];
export type StudyEntry = Schemas["StudyEntry"];
export type MetricInfo = Schemas["MetricInfo"];
export type InspectedFile = Schemas["InspectedFile"];
export type InspectReply = Schemas["InspectReply"];
export type FacingIntoMassReply = Schemas["FacingIntoMassReply"];
export type TypicalBuildingReply = Schemas["TypicalBuildingReply"];
export type TypicalBuildingWeightsReply = Schemas["TypicalBuildingWeightsReply"];
export type TypicalBuildingProgressReply = Schemas["TypicalBuildingProgressReply"];
export type TypicalBuildingLibraryEntry = Schemas["TypicalBuildingLibraryEntry"];
export type BaseImageInfo = Schemas["BaseImageInfo"];
export type ReportView = Schemas["ReportViewJson"];
export type BaseImageReply = Schemas["BaseImageReply"];
export type BaseImageAlignment = Schemas["BaseImageAlignment"];
export type RestoreBaseImageRequest = Schemas["RestoreBaseImageRequest"];

/** What a new study starts from: a metric (its defaults, no files), a criterion (its metric, period, mode settings and files), or one of
 * the two kinds of view study (from test surfaces, or from the new building). */
export type StudySource = { metric: string } | { from_criterion: string } | { view_from: "surfaces" | "building" };
/** A change of a study: what is not given stays; a target of null removes the target. */
export type StudyChange = Schemas["UpdateStudyRequest"];

export const TOKEN_HEADER = "X-USC-Token";
const TOKEN_QUERY_PARAMETER = "token";
const STORED_TOKEN_KEY = "usc.token";
const BLOB_ADDRESS_LIFETIME_MILLISECONDS = 10_000;

/** A reply that is not 2xx. *body* is the parsed JSON of the reply (the service's error models), or its text when it is not JSON. */
export class ApiError extends Error {
  constructor(readonly status: number, readonly body: unknown) {
    super(`The service answered ${status}`);
    this.name = "ApiError";
  }
}

/**
 * The token the launch address carries, which is then removed from the address bar so it is not copied or bookmarked.
 * It is kept in this tab's session storage, so a reload (which has no token in the address) finds it again; without
 * storage (blocked by the browser) a reload loses it. Without a token in the address, the kept one is returned.
 */
export function readTokenFromLaunchUrl(): string {
  const parameters = new URLSearchParams(window.location.search);
  const tokenInAddress = parameters.get(TOKEN_QUERY_PARAMETER);
  const token = tokenInAddress ?? readStoredToken();
  if (tokenInAddress !== null) storeToken(tokenInAddress);
  parameters.delete(TOKEN_QUERY_PARAMETER);
  const remainingQuery = parameters.toString();
  window.history.replaceState(null, "", window.location.pathname + (remainingQuery ? `?${remainingQuery}` : "") + window.location.hash);
  return token;
}

function readStoredToken(): string {
  try {
    return window.sessionStorage.getItem(STORED_TOKEN_KEY) ?? "";
  } catch {
    return "";
  }
}

function storeToken(token: string): void {
  try {
    window.sessionStorage.setItem(STORED_TOKEN_KEY, token);
  } catch {
    // storage is blocked: the token then lives only in this page load
  }
}

/**
 * What a failed request says about the service: 401 means this page has no valid token; a request that never got a reply means the
 * engine is not running.
 */
export function serviceProblemOf(error: unknown): "access_lost" | "engine_stopped" | "other" {
  if (error instanceof ApiError) return error.status === 401 ? "access_lost" : "other";
  return "engine_stopped";
}

/**
 * Hands *error* to *onServiceProblem* when the service is the cause (access lost, engine stopped) and says whether it did; false for
 * a failure the caller shows itself.
 */
export function reportServiceProblem(error: unknown, onServiceProblem: (error: unknown) => void): boolean {
  if (serviceProblemOf(error) === "other") return false;
  onServiceProblem(error);
  return true;
}

function projectPath(project: string): string {
  return `/api/projects/${encodeURIComponent(project)}`;
}

/** The body of a request refused for its settings (422 with field errors: ConfigErrorReply); null for another failure. */
export function configErrorOf(error: unknown): ConfigErrorReply | null {
  if (!(error instanceof ApiError) || error.status !== 422 || typeof error.body !== "object" || error.body === null) return null;
  return Array.isArray((error.body as Partial<ConfigErrorReply>).field_errors) ? (error.body as ConfigErrorReply) : null;
}

/** The service's own words for a refused request (its "detail", or the messages of its field errors); null for another failure. */
export function refusalDetailOf(error: unknown): string | null {
  if (!(error instanceof ApiError) || typeof error.body !== "object" || error.body === null) return null;
  const detail = (error.body as { detail?: unknown }).detail;
  if (typeof detail === "string") return detail;
  return configErrorOf(error)?.field_errors.map((fieldError) => fieldError.message).join(" ") ?? null;
}

/**
 * A failed request in words, the same wherever it is shown: the service's reason; a sentence with the status when the service
 * gave none (a 500 without a body the service wrote); or that the request did not reach the engine.
 */
export function failureTextOf(error: unknown): string {
  const reason = refusalDetailOf(error);
  if (reason !== null) return reason;
  return error instanceof ApiError ? messages.requestRefusedWithoutReason(error.status) : messages.requestDidNotReachEngine;
}

/** The address of an uploaded input file. A request for it needs the token header like any other. */
export function inputFileUrl(project: string, role: string, fileName: string): string {
  return `${projectPath(project)}/inputs/${encodeURIComponent(role)}/${encodeURIComponent(fileName)}`;
}

/** The address of the mesh of an uploaded input file as the engine reads it: a PLY in metres, whatever the format of the file. */
export function inputFileMeshUrl(project: string, role: string, fileName: string): string {
  return `${inputFileUrl(project, role, fileName)}/mesh`;
}

/** The address of a result file of the project's last run. A request for it needs the token header like any other. */
export function runFileUrl(project: string, path: string): string {
  return `${projectPath(project)}/run/files/${path.split("/").map(encodeURIComponent).join("/")}`;
}

/** The address of the zip archive of the project folder. A request for it needs the token header like any other. */
export function projectDownloadUrl(project: string): string {
  return `${projectPath(project)}/download`;
}

/** The address of the project's config.yaml as stored. A request for it needs the token header like any other. */
export function projectConfigUrl(project: string): string {
  return `${projectPath(project)}/config.yaml`;
}

async function send(token: string, address: string, method = "GET", body?: BodyInit, contentType?: string): Promise<Response> {
  const headers = new Headers({ [TOKEN_HEADER]: token });
  if (contentType) headers.set("Content-Type", contentType);
  const reply = await fetch(address, { method, headers, body });
  if (!reply.ok) {
    const text = await reply.text();
    let errorBody: unknown = text;
    try {
      errorBody = JSON.parse(text);
    } catch {
      // not JSON: the text stays as it is
    }
    throw new ApiError(reply.status, errorBody);
  }
  return reply;
}

/** A request whose reply is JSON; a given *payload* is sent as the JSON body. */
async function requestJson<Reply>(token: string, address: string, method = "GET", payload?: unknown): Promise<Reply> {
  const hasPayload = payload !== undefined;
  const reply = await send(token, address, method, hasPayload ? JSON.stringify(payload) : undefined, hasPayload ? "application/json" : undefined);
  return reply.json() as Promise<Reply>;
}

export const getHealth = (token: string) => requestJson<HealthReply>(token, "/api/health");
export const getModes = (token: string) => requestJson<ModeInfo[]>(token, "/api/modes");
export const getSchema = (token: string) => requestJson<Record<string, unknown>>(token, "/api/schema");
export const getExamples = (token: string) => requestJson<ExampleInfo[]>(token, "/api/examples");
export const listProjects = (token: string) => requestJson<ProjectSummary[]>(token, "/api/projects");

export const createProject = (token: string, name: string, mode?: string) =>
  requestJson<ProjectDetail>(token, "/api/projects", "POST", mode === undefined ? { name } : { name, mode });

export const getProject = (token: string, name: string) => requestJson<ProjectDetail>(token, projectPath(name));

export const createProjectFromExample = (token: string, name: string, example: string) =>
  requestJson<ProjectDetail>(token, `${projectPath(name)}/examples/${encodeURIComponent(example)}`, "POST");

export const getProjectsFolder = (token: string) => requestJson<ProjectsFolderReply>(token, "/api/projects-folder");

/** Shows the folder picker on this computer (the browser sends no path); resolves once it is closed. */
export const chooseProjectsFolder = (token: string) => requestJson<ProjectsFolderChoiceReply>(token, "/api/projects-folder/choose", "POST");

/** Moves the projects of the folder used before the last change to the one in use; resolves once they are moved. */
export const moveProjects = (token: string) => requestJson<MoveProjectsReply>(token, "/api/projects-folder/move-projects", "POST");

export const renameProject = (token: string, name: string, newName: string) =>
  requestJson<ProjectDetail>(token, `${projectPath(name)}/rename`, "POST", { new_name: newName });

/** Moves the project folder to the recycle bin; *confirmName* is the name the user typed, which the service checks again. */
export async function deleteProject(token: string, name: string, confirmName: string): Promise<void> {
  await send(token, `${projectPath(name)}?confirm_name=${encodeURIComponent(confirmName)}`, "DELETE");
}

export const resetProjectToExample = (token: string, name: string) =>
  requestJson<ProjectDetail>(token, `${projectPath(name)}/reset-to-example`, "POST");

/** A surface set made from picks on the surroundings: a new one (named *name*, or "Picked n"), or the picked set *replace*. */
export const pickSurfaceSet = (token: string, project: string, request: { picks: { point: number[]; ray: number[] }[]; name?: string; replace?: string }) =>
  requestJson<InputFileInfo>(token, `${projectPath(project)}/surface-sets/picked`, "POST", request);

/** Shows a stored test surface file by another name; the file keeps its stored name. */
export const renameSurfaceSet = (token: string, project: string, fileName: string, name: string) =>
  requestJson<InputFileInfo>(token, `${projectPath(project)}/surface-sets/${encodeURIComponent(fileName)}/name`, "PUT", { name });

/** The picks of a set picked on the surroundings (Edit picks). */
export const getSurfacePicks = (token: string, project: string, fileName: string) =>
  requestJson<Schemas["SurfacePicksReply"]>(token, `${projectPath(project)}/surface-sets/${encodeURIComponent(fileName)}/picks`);

/** An outline drawn on the ground: its vertices at one elevation, and its holes. */
export type GroundOutline = Schemas["GroundOutline"];

/** A surface set made from an outline drawn on the ground: a new one (named *name*, or "Ground n"), or the drawn set *replace*. */
export const drawSurfaceSet = (token: string, project: string, request: { outline: GroundOutline; name?: string; replace?: string }) =>
  requestJson<InputFileInfo>(token, `${projectPath(project)}/surface-sets/drawn`, "POST", request);

/** The outline of a set drawn on the ground (Edit outline). */
export const getGroundOutline = (token: string, project: string, fileName: string) =>
  requestJson<GroundOutline>(token, `${projectPath(project)}/surface-sets/${encodeURIComponent(fileName)}/outline`);

/** Whether the app reruns the carving as its settings change (Settings > Carving); stored in the project, during a run too. */
export async function setCarvingUpdates(token: string, project: string, on: boolean): Promise<void> {
  await send(token, `${projectPath(project)}/carving-updates`, "PUT", JSON.stringify({ on }), "application/json");
}

/** Stores the view of the project report's 3D pictures; null: the standard one. During a run too. */
export async function setReportView(token: string, project: string, view: ReportView | null): Promise<void> {
  await send(token, `${projectPath(project)}/report-view`, "PUT", JSON.stringify({ view }), "application/json");
}

// The pictures of the start screen's tiles. The fingerprint in an address changes with the picture, so a new one is not taken from the cache.
export const projectPictureUrl = (project: string, fingerprint: string) => `${projectPath(project)}/picture?v=${encodeURIComponent(fingerprint)}`;
export const examplePictureUrl = (example: string, fingerprint: string) =>
  `/api/examples/${encodeURIComponent(example)}/picture?v=${encodeURIComponent(fingerprint)}`;

export const getPicture = async (token: string, address: string): Promise<Blob> => (await send(token, address)).blob();

/** Stores the picture the app drew of the project, a JPEG, with the fingerprint of what it shows. During a run too. */
export async function saveProjectPicture(token: string, project: string, fingerprint: string, picture: Blob): Promise<void> {
  const form = new FormData();
  form.append("file", picture, "picture.jpg");
  await send(token, `${projectPath(project)}/picture/${fingerprint}`, "PUT", form);     // the browser sets the multipart boundary
}

/** Opens the project folder in the file manager of this computer. */
export async function openProjectFolder(token: string, name: string): Promise<void> {
  await send(token, `${projectPath(name)}/open-folder`, "POST");
}

export async function addInput(token: string, project: string, role: string, file: File): Promise<InputFilesReply> {
  const form = new FormData();
  form.append("file", file);
  const reply = await send(token, `${projectPath(project)}/inputs/${encodeURIComponent(role)}`, "POST", form);    // the browser sets the multipart boundary
  return reply.json();
}

/** *dropTargetPicks*: a surface set that criteria pick as a target is removed too, and leaves their targets (the service asks first, 422). */
export const removeInput = (token: string, project: string, role: string, fileName: string, dropTargetPicks = false) =>
  requestJson<InputFilesReply>(token, `${inputFileUrl(project, role, fileName)}${dropTargetPicks ? "?drop_target_picks=true" : ""}`, "DELETE");

/** Adds a removed input back from inputs/removed/<role>/<keptAs> as *fileName* (the undo of a removal). */
export const restoreRemovedInput = (token: string, project: string, role: string, keptAs: string, fileName: string) =>
  requestJson<InputFilesReply>(token, `${projectPath(project)}/inputs/${encodeURIComponent(role)}/restore`, "POST", { kept_as: keptAs, file_name: fileName });

/** How many removed inputs the project folder keeps under inputs/removed/. */
export const getRemovedInputs = (token: string, project: string) =>
  requestJson<RemovedInputsReply>(token, `${projectPath(project)}/removed-inputs`);

export async function openRemovedInputsFolder(token: string, project: string): Promise<void> {
  await send(token, `${projectPath(project)}/removed-inputs/open-folder`, "POST");
}

// The base image: one PNG or JPEG per project, kept apart from the input roles; every route answers with
// the image as stored (null without one).
export const getBaseImage = (token: string, project: string) => requestJson<BaseImageReply>(token, `${projectPath(project)}/base-image`);

/** Adds the image, or replaces the one there (which keeps its opacity). */
export async function addBaseImage(token: string, project: string, file: File): Promise<BaseImageReply> {
  const form = new FormData();
  form.append("file", file);
  const reply = await send(token, `${projectPath(project)}/base-image`, "POST", form);     // the browser sets the multipart boundary
  return reply.json();
}

/** Removes the image; it is kept under inputs/removed/base_image/ as the reply's kept_as, for the undo. */
export const removeBaseImage = (token: string, project: string) =>
  requestJson<BaseImageReply>(token, `${projectPath(project)}/base-image`, "DELETE");

/** The undo of a removal: the kept file back, with the alignment and opacity it had. */
export const restoreBaseImage = (token: string, project: string, body: RestoreBaseImageRequest) =>
  requestJson<BaseImageReply>(token, `${projectPath(project)}/base-image/restore`, "POST", body);

/** Stores where the image lies; null: the starting placement, which the app works out. */
export const saveBaseImageAlignment = (token: string, project: string, alignment: BaseImageAlignment | null) =>
  requestJson<BaseImageReply>(token, `${projectPath(project)}/base-image/alignment`, "PUT", { alignment });

export const saveBaseImageOpacity = (token: string, project: string, opacity: number) =>
  requestJson<BaseImageReply>(token, `${projectPath(project)}/base-image/opacity`, "PUT", { opacity });

/** The address of the stored image; *version* changes with the file, so a replaced image is not taken from the cache. Needs the token header. */
export function baseImageFileUrl(project: string, version: string): string {
  return `${projectPath(project)}/base-image/file?v=${encodeURIComponent(version)}`;
}

/** The address of the joined maximum volume the engine carves (from the mesh files or the sites). Needs the token header. */
export function joinedMaxVolumeUrl(project: string): string {
  return `${projectPath(project)}/max-volume`;
}

/** The part of the maximum volume below the base heights, which the view draws solid. Needs the token header. */
export function baseVolumeUrl(project: string): string {
  return `${projectPath(project)}/base-volume`;
}

/** What the maximum volume is made from, the sites, and the joined maximum volume's bounds and grid. */
export const getSites = (token: string, project: string) => requestJson<SitesReply>(token, `${projectPath(project)}/sites`);

/** The closed polylines of a DXF or OBJ file as outlines placed in the model; the file is kept, no site added. */
export async function readOutlines(token: string, project: string, file: File): Promise<OutlinesReply> {
  const form = new FormData();
  form.append("file", file);
  const reply = await send(token, `${projectPath(project)}/outlines`, "POST", form);
  return reply.json();
}

/** The height of the top of the terrain at each plan point [x, y]; null where there is none (Place on terrain). */
export const terrainHeights = (token: string, project: string, points: number[][]) =>
  requestJson<Schemas["TerrainHeightsReply"]>(token, `${projectPath(project)}/terrain-heights`, "POST", { points });

/** Store the whole list of sites; a site that cannot make a volume is refused (422) with every such site named. */
export const saveSites = (token: string, project: string, sites: SiteJson[]) =>
  requestJson<SitesReply>(token, `${projectPath(project)}/sites`, "PUT", { sites });

/** The drawn context blocks, and whether their mesh can be read. */
export const getContextBlocks = (token: string, project: string) => requestJson<ContextBlocksReply>(token, `${projectPath(project)}/context-blocks`);

/** Store the whole list of drawn context blocks; 422 names every block that is refused (overlaps, names, outlines). */
export const putContextBlocks = (token: string, project: string, blocks: ContextBlockJson[]) =>
  requestJson<ContextBlocksReply>(token, `${projectPath(project)}/context-blocks`, "PUT", { blocks });

/** The project's view features (squares of bearing and altitude), the eye height of the window that paints them, and the id the next feature takes. */
export const getViewFeatures = (token: string, project: string) => requestJson<ViewFeaturesReply>(token, `${projectPath(project)}/view-features`);

/** Store the whole list of view features and the eye height; 422 gives every problem as sentences, and nothing changes. */
export const saveViewFeatures = (token: string, project: string, body: ViewFeaturesBody) =>
  requestJson<ViewFeaturesReply>(token, `${projectPath(project)}/view-features`, "PUT", body);

/** The view features a Views criterion keeps in view, by id, in order. */
export const setCriterionViewFeatures = (token: string, project: string, criterionId: string, ids: number[]) =>
  requestJson<CriterionEntry>(token, `${projectPath(project)}/criteria/${encodeURIComponent(criterionId)}/view-features`, "PUT", { ids });

/** What a Views criterion looks at and the surface sets (stored file names, in order) it picks as targets; the picks are kept while it looks at distant features. */
export const setViewTargets = (token: string, project: string, criterionId: string, lookAt: ViewLookAt, files: string[]) =>
  requestJson<CriterionEntry>(token, `${projectPath(project)}/criteria/${encodeURIComponent(criterionId)}/view-targets`, "PUT",
                              { look_at: lookAt, files } satisfies ViewTargetPicksRequest);

/** The drawn blocks alone as one mesh, for the Context layer. */
export function contextBlocksMeshUrl(project: string): string {
  return `${projectPath(project)}/context-blocks/mesh`;
}

/** Store the max height and the base height of the sites; 422 names every site they refuse. */
export const setHeights = (token: string, project: string, heights: Heights) =>
  requestJson<SitesReply>(token, `${projectPath(project)}/heights`, "PUT", heights);

/** Make the maximum volume from the mesh files or from the sites; the other input's data is kept. */
export const setMaxVolumeSource = (token: string, project: string, source: MaxVolumeSource) =>
  requestJson<SitesReply>(token, `${projectPath(project)}/max-volume-source`, "PUT", { source });

/** The stored files of a role (for the test surfaces, every criterion's), with their triangle counts. */
export const getInputFiles = (token: string, project: string, role: string) =>
  requestJson<InputFileInfo[]>(token, `${projectPath(project)}/inputs/${encodeURIComponent(role)}`);

export const getStageStatus = (token: string, project: string) =>
  requestJson<StageStatusReply>(token, `${projectPath(project)}/stage-status`);

/** Forgets the notices of input files changed in the project folder; a missing file stays listed. */
/** The user chose the mode of a new project: it is not asked again. */
/** The prompt to check face directions in Inspect was answered: it is not shown again in this project. */
export async function markInspectPromptAnswered(token: string, project: string): Promise<void> {
  await send(token, `${projectPath(project)}/inspect-prompt-answered`, "POST");
}

export async function markModeChosen(token: string, project: string): Promise<void> {
  await send(token, `${projectPath(project)}/mode-chosen`, "POST");
}

export async function dismissInputChanges(token: string, project: string): Promise<void> {
  await send(token, `${projectPath(project)}/input-changes`, "DELETE");
}

/** The settings that belong to a criterion; every other setting is shared by the criteria. */
export const getCriterionKeys = (token: string) => requestJson<string[]>(token, "/api/criterion-keys");

/** A city of the list that comes with the app: name, country, latitude, longitude (degrees), time zone (hours from UTC, standard
 * time), population, and the other names it is found by. */
export type CityRow = [name: string, country: string, latitude: number, longitude: number, timeZone: number, population: number, otherNames: string[]];

/** The cities the Location group finds by name, the largest first (the service reads them from its package: no network). */
export const getCities = (token: string) => requestJson<{ cities: CityRow[] }>(token, "/api/cities");

/** The country outlines of the Location group's world map: rings of longitude, latitude, longitude, latitude, ... in degrees. */
export const getWorldOutline = (token: string) => requestJson<{ rings: number[][] }>(token, "/api/world-outline");

/** Saves the settings the criteria share (no mode); the reply holds them as stored. */
export const putSharedSettings = (token: string, project: string, values: Record<string, unknown>) =>
  requestJson<ConfigReply>(token, `${projectPath(project)}/shared-settings`, "PUT", { values });

/** The settings of one criterion with the shared ones. */
export const getCriterionSettings = (token: string, project: string, criterionId: string) =>
  requestJson<CriterionSettingsReply>(token, `${criterionPath(project, criterionId)}/settings`);

function criterionPath(project: string, criterionId: string): string {
  return `${projectPath(project)}/criteria/${encodeURIComponent(criterionId)}`;
}

/** *address* with the query of the criterion whose results are wanted; without one the service picks its default criterion. */
function forCriterion(address: string, criterionId?: string): string {
  return criterionId === undefined ? address : `${address}?criterion=${encodeURIComponent(criterionId)}`;
}

/** Adds a criterion of *mode* at the end of the chain; without a *name* the service names it from the mode. */
export const addCriterion = (token: string, project: string, mode: string, name?: string) =>
  requestJson<CriterionEntry>(token, `${projectPath(project)}/criteria`, "POST", name === undefined ? { mode } : { mode, name });

/**
 * Changes what is given of a criterion's name, colour, bypass, settings and Which hours count (energy_weighted: by the typical
 * building); what is not given stays.
 */
export const updateCriterion = (token: string, project: string, criterionId: string,
                                changes: { name?: string; colour?: string; bypassed?: boolean; energy_weighted?: boolean; values?: Record<string, unknown> }) =>
  requestJson<CriterionEntry>(token, criterionPath(project, criterionId), "PATCH", changes);

export async function deleteCriterion(token: string, project: string, criterionId: string): Promise<void> {
  await send(token, criterionPath(project, criterionId), "DELETE");
}

export const duplicateCriterion = (token: string, project: string, criterionId: string) =>
  requestJson<CriterionEntry>(token, `${criterionPath(project, criterionId)}/duplicate`, "POST");

/** Puts the criteria in the order of *ids*, which has each criterion once; the reply is the list in that order. */
export const reorderCriteria = (token: string, project: string, ids: string[]) =>
  requestJson<CriterionEntry[]>(token, `${projectPath(project)}/criteria/order`, "PUT", { ids });

export async function addCriterionTestSurface(token: string, project: string, criterionId: string, file: File): Promise<CriterionEntry> {
  const form = new FormData();
  form.append("file", file);
  const reply = await send(token, `${criterionPath(project, criterionId)}/test-surfaces`, "POST", form);    // the browser sets the multipart boundary
  return reply.json();
}

/** Lets the criterion use a test surface file that is stored already (not a React hook, whatever the name says). */
export const reuseTestSurface = (token: string, project: string, criterionId: string, fileName: string) =>
  requestJson<CriterionEntry>(token, `${criterionPath(project, criterionId)}/test-surfaces/${encodeURIComponent(fileName)}`, "PUT");

export const removeCriterionTestSurface = (token: string, project: string, criterionId: string, fileName: string) =>
  requestJson<CriterionEntry>(token, `${criterionPath(project, criterionId)}/test-surfaces/${encodeURIComponent(fileName)}`, "DELETE");

// The typical building of the project, which an energy-weighted Solar heating criterion counts its hours by -----------------

/** The library of typical buildings, apart from projects: the examples (read-only) in their order, then the user's own by name. */
export const getTypicalBuildingLibrary = (token: string) => requestJson<TypicalBuildingLibraryEntry[]>(token, "/api/typical-building-library");

/** Saves *values* as a new own entry of the library (Save as new); 422 for a name or a value, 409 for a name in use. */
export const addTypicalBuildingLibraryEntry = (token: string, name: string, values: Record<string, unknown>) =>
  requestJson<TypicalBuildingLibraryEntry>(token, "/api/typical-building-library", "POST", { name, values });

/** Renames an own entry, or replaces its values (Save to library); 409 for an example. */
export const updateTypicalBuildingLibraryEntry = (token: string, entryId: string, change: { name?: string; values?: Record<string, unknown> }) =>
  requestJson<TypicalBuildingLibraryEntry>(token, `/api/typical-building-library/${encodeURIComponent(entryId)}`, "PUT", change);

/** Deletes an own entry; 409 for an example. The projects that came from it keep their copy and its name. */
export async function deleteTypicalBuildingLibraryEntry(token: string, entryId: string): Promise<void> {
  await send(token, `/api/typical-building-library/${encodeURIComponent(entryId)}`, "DELETE");
}

/** The project's typical building (no values and the state not_chosen until one is chosen), the library entry it came from and the state of its weights. */
export const getTypicalBuilding = (token: string, project: string) => requestJson<TypicalBuildingReply>(token, `${projectPath(project)}/typical-building`);

/**
 * Saves the values; a value that is not valid is 422 with its field ("wwr.sw" for a window share). With *libraryId* (choosing an
 * entry of the library) the building comes from that entry; without it, from the entry it came from.
 */
export const putTypicalBuilding = (token: string, project: string, values: Record<string, unknown>, libraryId?: string) =>
  requestJson<TypicalBuildingReply>(token, `${projectPath(project)}/typical-building`, "PUT",
                                    libraryId === undefined ? { values } : { values, library_id: libraryId });

/** Calculates the weights of the stored building with the project's weather file (about 9 s); 404 without a weather file. */
export const calculateTypicalBuilding = (token: string, project: string) =>
  requestJson<TypicalBuildingReply>(token, `${projectPath(project)}/typical-building/calculate`, "POST");

/** How far the calculation of the weights under way (Calculate's or a run's) has come: share_done 0 to 1, null when none is. */
export const getTypicalBuildingProgress = (token: string, project: string) =>
  requestJson<TypicalBuildingProgressReply>(token, `${projectPath(project)}/typical-building/progress`);

/** The weights of the last calculation and the hours with the sun up, 8,760 each, hour 0 at 1 January 0:00; 404 before the first. */
export const getTypicalBuildingWeights = (token: string, project: string) =>
  requestJson<TypicalBuildingWeightsReply>(token, `${projectPath(project)}/typical-building/weights`);

// The studies of the Simulate workspace (apart from the criteria) --------------------------------------------------------------

function studyPath(project: string, studyId: string): string {
  return `${projectPath(project)}/studies/${encodeURIComponent(studyId)}`;
}

/** The studies in order with the state of their results, and the metrics a study can show. */
export const getStudies = (token: string, project: string) => requestJson<StudiesReply>(token, `${projectPath(project)}/studies`);

/** Adds a study at the end. */
export const addStudy = (token: string, project: string, source: StudySource) =>
  requestJson<StudyEntry>(token, `${projectPath(project)}/studies`, "POST", source);

export const updateStudy = (token: string, project: string, studyId: string, change: StudyChange) =>
  requestJson<StudyEntry>(token, studyPath(project, studyId), "PATCH", change);

/** Adds a copy of a study (its metric, settings and files, not its results) at the end. */
export const duplicateStudy = (token: string, project: string, studyId: string) =>
  requestJson<StudyEntry>(token, `${studyPath(project, studyId)}/duplicate`, "POST");

export async function deleteStudy(token: string, project: string, studyId: string): Promise<void> {
  await send(token, studyPath(project, studyId), "DELETE");
}

/** Puts the studies in the order of *ids*, which has each study once; the reply is the list in that order. */
export const reorderStudies = (token: string, project: string, ids: string[]) =>
  requestJson<StudyEntry[]>(token, `${projectPath(project)}/studies/order`, "PUT", { ids });

/** Uploads a test surface file to the study (multipart, as a criterion's); a stored file of that name is replaced for every criterion and study that lists it. */
export async function addStudyTestSurface(token: string, project: string, studyId: string, file: File): Promise<StudyEntry> {
  const form = new FormData();
  form.append("file", file);
  const reply = await send(token, `${studyPath(project, studyId)}/test-surfaces`, "POST", form);    // the browser sets the multipart boundary
  return reply.json();
}

/** Lets the study use a test surface file that is stored already (not a React hook, whatever the name says). */
export const useStudyTestSurface = (token: string, project: string, studyId: string, fileName: string) =>
  requestJson<StudyEntry>(token, `${studyPath(project, studyId)}/test-surfaces/${encodeURIComponent(fileName)}`, "PUT");

export const removeStudyTestSurface = (token: string, project: string, studyId: string, fileName: string) =>
  requestJson<StudyEntry>(token, `${studyPath(project, studyId)}/test-surfaces/${encodeURIComponent(fileName)}`, "DELETE");

/** Runs the studies that can run, as one run of the run worker (stage "simulate"); its events are read as a run's. */
export const startSimulation = (token: string, project: string, studyId?: string) => requestJson<StartRunReply>(token, `${projectPath(project)}/simulate${studyId === undefined ? "" : `?study_id=${encodeURIComponent(studyId)}`}`, "POST");

/**
 * The test point patches of the study's last result and the values of each geometry, as the service packs them (binary). With the
 * points key of patches the page holds, the service leaves the patches out while the result's points are still those.
 */
export async function getStudyValues(token: string, project: string, studyId: string, heldPointsKey?: string): Promise<ArrayBuffer> {
  const query = heldPointsKey === undefined ? "" : `?points_key=${encodeURIComponent(heldPointsKey)}`;
  return (await send(token, `${studyPath(project, studyId)}/values${query}`)).arrayBuffer();
}

/** The sky patches of a study's last result with the value each carried; null for a sun hours study or a result without them. */
export async function getStudySkyPatches(token: string, project: string, studyId: string): Promise<SkyDome | null> {
  return requestJson<SkyDome | null>(token, `${studyPath(project, studyId)}/sky-patches`);
}

// Inspect: what each input file holds, and the orientation of the test surfaces (turn a surface, restore the original).
function testSurfaceInspectPath(project: string, fileName: string): string {
  return `${projectPath(project)}/inspect/test_surfaces/${encodeURIComponent(fileName)}`;
}

export const getInspection = (token: string, project: string) => requestJson<InspectReply>(token, `${projectPath(project)}/inspect`);

/** The triangles of a test surfaces file with the surface each belongs to, as the service packs them (binary). */
export async function getInspectionGeometry(token: string, project: string, fileName: string): Promise<ArrayBuffer> {
  return (await send(token, `${testSurfaceInspectPath(project, fileName)}/geometry`)).arrayBuffer();
}

/** The surfaces of a test surfaces file that face into the context or the maximum volume, worked out only when the user asks. */
export const getFacingIntoMass = (token: string, project: string, fileName: string) =>
  requestJson<FacingIntoMassReply>(token, `${testSurfaceInspectPath(project, fileName)}/facing-into-mass`);

/**
 * Turns the given surfaces of a test surfaces file over (the service keeps the original on the first turn). *version* is the
 * version of the file they were turned on (InspectedFile.version): the service refuses the turn when the file stored now is another
 * (isStoredFileChanged).
 */
export const turnSurfaces = (token: string, project: string, fileName: string, surfaces: number[], version: string) =>
  requestJson<InspectedFile>(token, `${testSurfaceInspectPath(project, fileName)}/turn`, "POST", { surfaces, version });

/** Puts the kept original of a test surfaces file back, in place of the *version* Inspect read (refused when another is stored). */
export const restoreOriginal = (token: string, project: string, fileName: string, version: string) =>
  requestJson<InspectedFile>(token, `${testSurfaceInspectPath(project, fileName)}/restore`, "POST", { version });

/** Says whether a request was refused because a run is active. Other conflicts have the status 409 as well. */
export function isRunActive(error: unknown): boolean {
  return error instanceof ApiError && error.status === 409 && typeof error.body === "object" && error.body !== null
    && (error.body as { run_active?: unknown }).run_active === true;
}

/** A turn or a restore refused because the file changed in the project folder since the check read it (409, stored_file_changed). */
export function isStoredFileChanged(error: unknown): boolean {
  return error instanceof ApiError && error.status === 409 && typeof error.body === "object" && error.body !== null
    && (error.body as { stored_file_changed?: unknown }).stored_file_changed === true;
}

export const getSunPath = (token: string, project: string, criterionId?: string) =>
  requestJson<SunPath>(token, forCriterion(`${projectPath(project)}/sun-path`, criterionId));

/** Simulate's sun path: the arcs of the equinox and the solstices, the hour lines, and the arc of *date* ("MM-DD"), with the clock in
 * *timeBasis* ("standard", "solar", "daylight_saving"); 404 without a weather file. */
export const getSunChart = (token: string, project: string, date: string, timeBasis = "standard") =>
  requestJson<SunChart>(token, `${projectPath(project)}/sun-chart?${new URLSearchParams({ date, time_basis: timeBasis })}`);

/** The sun above the horizon every *step* minutes from *start* to *end* (minutes of the day) on each day from *from* to *to* ("MM-DD"). */
export const getSunPositions = (token: string, project: string, range: { from: string; to: string; start: number; end: number; step: number; time_basis?: string }) =>
  requestJson<SunPositions>(token, `${projectPath(project)}/sun-positions?${new URLSearchParams(Object.entries(range).map(([key, value]) => [key, String(value)]))}`);
export const getColdPeriod = (token: string, project: string, baseTemperature: number) =>
  requestJson<ColdPeriodReply>(token, `${projectPath(project)}/cold-period?base_temperature=${encodeURIComponent(String(baseTemperature))}`);

/** Starts a run of the given stages; without *produce* the service runs its default (export and massing). */
export const startRun = (token: string, project: string, produce?: string[]) =>
  requestJson<StartRunReply>(token, `${projectPath(project)}/runs`, "POST", produce === undefined ? {} : { produce });

export const cancelRun = (token: string, runId: string) =>
  requestJson<CancelRunReply>(token, `/api/runs/${encodeURIComponent(runId)}/cancel`, "POST");

export const getRunSummary = (token: string, project: string) => requestJson<RunSummary>(token, `${projectPath(project)}/run/summary`);
export const getSkippedSurfaces = (token: string, project: string, criterionId?: string) =>
  requestJson<SkippedSurfaces | null>(token, forCriterion(`${projectPath(project)}/run/skipped-surfaces`, criterionId));
export const getSkyPatches = (token: string, project: string, criterionId?: string) =>
  requestJson<SkyDome | null>(token, forCriterion(`${projectPath(project)}/run/sky-patches`, criterionId));
/** Per feature of a Views criterion's run, its squares and the share of each still seen; null for a run of another mode. */
export const getViewSquares = (token: string, project: string, criterionId?: string) =>
  requestJson<ViewSquaresResult | null>(token, forCriterion(`${projectPath(project)}/run/view-squares`, criterionId));
/** Per target of a Views criterion that looks at targets, its patches and the share of each still seen; null for any other run. */
export const getViewTargets = (token: string, project: string, criterionId?: string) =>
  requestJson<ViewTargetsResult | null>(token, forCriterion(`${projectPath(project)}/run/view-targets`, criterionId));

/** The score points of the last run as the service packs them (binary); of the criterion given, else of the last criterion that is on. */
export async function getScorePoints(token: string, project: string, criterionId?: string): Promise<ArrayBuffer> {
  return (await send(token, forCriterion(`${projectPath(project)}/run/score-points`, criterionId))).arrayBuffer();
}

/** Which criterion removed each voxel of the grid, as the service packs it (binary). */
export async function getCarvedByCriterion(token: string, project: string): Promise<ArrayBuffer> {
  return (await send(token, `${projectPath(project)}/run/carved-by-criterion`)).arrayBuffer();
}

/** A result file of the last run as text (the run report). */
export async function getRunFileText(token: string, project: string, path: string): Promise<string> {
  return (await send(token, runFileUrl(project, path))).text();
}

/** A result file of the last run as parsed JSON (plates.json). */
export async function getRunFileJson<Reply>(token: string, project: string, path: string): Promise<Reply> {
  return (await send(token, runFileUrl(project, path))).json() as Promise<Reply>;
}

/**
 * Saves a file of the service to the computer under *fileName*. A plain link cannot send the token header, so the file is
 * fetched with it and offered through a blob address.
 */
export async function downloadWithToken(token: string, address: string, fileName: string): Promise<void> {
  saveBlob(await (await send(token, address)).blob(), fileName);
}

/** Saves *blob* to the computer under *fileName*, through a blob address and a link in the page. */
export function saveBlob(blob: Blob, fileName: string): void {
  const blobAddress = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = blobAddress;
  link.download = fileName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  // Kept for a while after the click: a browser that starts the download later (Firefox) would lose a revoked address.
  setTimeout(() => URL.revokeObjectURL(blobAddress), BLOB_ADDRESS_LIFETIME_MILLISECONDS);
}
