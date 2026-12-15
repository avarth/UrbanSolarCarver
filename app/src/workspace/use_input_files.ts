// The input files of an open project (ProjectWorkspace): the lists the service keeps for each role, the weather file's place, the site's
// location and the notice about a new weather file or a site in the other hemisphere, the local origin the meshes are drawn around, the meshes themselves
// (input_meshes.ts), and the requests that add or remove a file. The uploads and removals under way are followed, so the app can
// wait for them before a rename, reset or delete of the project. A removed file is kept under inputs/removed/ of the project
// folder: the last removal can be undone until the next upload or removal, and the Site section says how many are kept.
import { useEffect, useRef, useState } from "react";
import {
  addInput, contextBlocksMeshUrl, failureTextOf, getContextBlocks, getInputFiles, getProject, getRemovedInputs, baseVolumeUrl, getSites, joinedMaxVolumeUrl,
  openRemovedInputsFolder, putContextBlocks, removeInput, reportServiceProblem, restoreRemovedInput, saveSites, setHeights as storeHeights, setMaxVolumeSource,
  type InputFileInfo, type InputFilesReply, type MaxVolumeSource, type ModeInfo, type ProjectDetail, type SiteLocationReply, type SitesReply,
} from "../api_client/client";
import { NO_HEIGHTS, baseHeightOf, heightsOf, type Heights, type Site, type SiteOverlap } from "../sites/site_geometry";
import { siteRulesAfterSitesChange } from "../sites/site_rules_following";

type SiteRulesByName = Record<string, unknown>;
interface SitesStep { sites: Site[]; rules: SiteRulesByName | null }
import { useProjectSession } from "../api_client/project_session";
import { hemisphereOfLatitude, seasonsOfLatitude, type Hemisphere } from "../settings_form/analysis_period";
import { shownValue, type FormState, type SettingsForm } from "../settings_form/form_state";
import { localOrigin, type Bounds3, type Point3 } from "../viewer/local_origin";
import { useInputGeometry, type InputGeometry, type MeshRole } from "../steps/input_meshes";
import { inputProblemText, type AddInputFiles, type InputRole, type RemoveInputFile } from "../common/InputBox";
import { analysisPeriodOf } from "../steps/sun_path_request";
import type { LastRemoval } from "../common/last_removal";
import type { WeatherFileChange } from "../settings_form/weather_change_notice";
import type { SiteState } from "../settings_form/LocationLead";
import { LOCATION_SETTINGS } from "../settings_form/site_location";

const NO_SHIFT: Point3 = [0, 0, 0];

export interface InputFilesContext {
  project: ProjectDetail;
  modes: ModeInfo[];
  /** The form the steps show, read when a weather file is added. */
  currentForm: () => FormState;
  /** The shared settings' form: a save of its unchanged settings brings the grid plan that follows a new maximum volume. */
  sharedForm: Pick<SettingsForm, "dispatch">;
  refreshStageStatus: () => void;
  /** Told whenever a role's meshes are loaded: the view frames the inputs. */
  onInputsLoaded: () => void;
  /** Told of each file an import adds under a new name (not of a file it replaces), with its stored name. */
  onFileAdded?: (role: InputRole, fileName: string) => void;
}

/** The site's location, its distance from the weather file and the file's time zone, from a project or input-files reply. */
function siteOf(reply: Pick<ProjectDetail, "site_location" | "weather_distance_km" | "weather_time_zone">): SiteState {
  return { location: reply.site_location, weatherDistanceKm: reply.weather_distance_km, weatherTimeZone: reply.weather_time_zone };
}

/** The site's latitude, longitude and time zone. */
type LocationValues = Record<typeof LOCATION_SETTINGS[number], number>;

/** The last removal of an input file, which its Undo adds back. */
interface Removal {
  role: InputRole;
  fileName: string;
  /** The name the file was shown by. */
  name: string;
  keptAs: string;
  /** A weather file removed while the location came from it: the location the service kept from it as typed values; else null. */
  keptLocation: LocationValues | null;
}

export interface InputFiles {
  files: Record<InputRole, InputFileInfo[]>;
  joinedBounds: Bounds3 | null;
  /** The corner the meshes are drawn around; it follows the maximum volume only. */
  origin: Point3;
  weather: {
    location: string | null;
    /** The site's location and its distance from the weather file, as the service last said (the project and input-files replies). */
    site: SiteState;
    /** Asks the service again, after the saved location changed: the source, the file's values and the distance depend on it. */
    refreshSite: () => void;
    /** Goes up whenever the weather file is added, replaced or removed: the service keeps one name for it, so its file list may not change. */
    fileRevision: number;
    /**
     * The weather file added or replaced last in this session, or the location that moved the site to the other hemisphere, for the
     * notice over the criterion's settings; null before one, and once it is dismissed.
     */
    fileChange: WeatherFileChange | null;
    setFileChange: (change: WeatherFileChange | null) => void;
  };
  /** Goes up for a mesh role whenever its files change, so their meshes are fetched again. */
  inputRevisions: Record<MeshRole, number>;
  addFiles: AddInputFiles;
  removeFile: RemoveInputFile;
  /** The last removal, with its undo, until the next upload or removal; null when there is none. */
  lastRemoval: LastRemoval | null;
  /** The removed files the project folder keeps under inputs/removed/, and opening that folder (resolves with the reason it could not). */
  removedFiles: { count: number; show: () => Promise<string | null> };
  /** The stored test surface files, as the service lists them after a change by a criterion: the 3D view loads them again. */
  storeTestSurfaceFiles: (stored: InputFileInfo[]) => void;
  /**
   * Asks for the files of *roles* again after the service built files changed in the project folder into the project: their
   * lists (triangle counts) and meshes, and for a maximum volume or weather file the bounds, the place and the latitude.
   */
  reloadRoles: (roles: string[]) => void;
  /** Follows a request until its reply is in (the app waits for it before a rename, reset or delete of the project). */
  followedInputChange: <Reply>(change: Promise<Reply>) => Promise<Reply>;
  inputChangesUnderWay: { current: Set<Promise<unknown>> };
  /** Resolves once the uploads and removals of input files under way have ended. */
  waitForInputChanges: () => Promise<void>;
  meshes: Record<MeshRole, InputGeometry>;
  /** The part of the maximum volume below the base heights (none without one): the view draws it solid and the rest dotted. */
  baseVolume: InputGeometry;
  sites: SitesInput;
  contextBlocks: ContextBlocksInput;
  /** The drawn blocks alone (none without blocks), drawn in the Context layer with the context files. */
  contextBlocksMesh: InputGeometry;
}

/** The drawn context blocks (design/context-blocks.md): a block is a Site without base height or original. */
export interface ContextBlocksInput {
  blocks: Site[];
  /** Store the whole list; resolves to null once saved, or the service's reason it was refused (the blocks shown go back). */
  save: (blocks: Site[]) => Promise<string | null>;
  undo: () => void;
  redo: () => void;
  canUndo: boolean;
  canRedo: boolean;
  /** The service's reason the last change was refused, until the next change. */
  refusal: string | null;
}

/** The sites of the project and what its maximum volume is made from (design/site-input.md). */
export interface SitesInput {
  /** Null until the service has said. */
  source: MaxVolumeSource | null;
  sites: Site[];
  /** The pairs of sites that overlap in plan, as the service's last reply said (design/site-holes.md). */
  overlaps: SiteOverlap[];
  /** Store the whole list; resolves to null once saved, or the service's reason it was refused (the sites shown go back). */
  save: (sites: Site[]) => Promise<string | null>;
  setSource: (source: MaxVolumeSource) => Promise<void>;
  /** The max height and base height of the sites (design/base-height.md). */
  heights: Heights;
  /** Store the heights; resolves to null once saved, or the service's reason it refused them (the heights shown go back). */
  setHeights: (heights: Heights) => Promise<string | null>;
  undo: () => void;
  redo: () => void;
  canUndo: boolean;
  canRedo: boolean;
  /** The service's reason the last change was refused, until the next change. */
  refusal: string | null;
}

const UNDO_DEPTH = 50;
const MAX_VOLUME_FILE = [{ name: "max_volume.ply", triangle_count: 0 }];
const BASE_VOLUME_FILE = [{ name: "base_volume.ply", triangle_count: 0 }];
const CONTEXT_BLOCKS_FILE = [{ name: "context_blocks.ply", triangle_count: 0 }];

export function useInputFiles(context: InputFilesContext): InputFiles {
  const { token, onServiceProblem } = useProjectSession();
  const { project, modes, currentForm, sharedForm, refreshStageStatus, onInputsLoaded, onFileAdded } = context;
  // The uploads and removals of input files under way, each until its reply (and the save it may start) is in.
  const inputChangesUnderWay = useRef(new Set<Promise<unknown>>());
  const waitForInputChanges = async () => {
    await Promise.allSettled(inputChangesUnderWay.current);
  };
  const followedInputChange = <Reply,>(change: Promise<Reply>): Promise<Reply> => {
    inputChangesUnderWay.current.add(change);
    void change.finally(() => inputChangesUnderWay.current.delete(change)).catch(() => {});
    return change;
  };
  const [files, setFiles] = useState<Record<InputRole, InputFileInfo[]>>({
    max_volume: project.inputs.max_volume ?? [], test_surfaces: project.inputs.test_surfaces ?? [], context: project.inputs.context ?? [],
    terrain: project.inputs.terrain ?? [], weather: project.inputs.weather ?? [],
  });
  const [joinedBounds, setJoinedBounds] = useState<Bounds3 | null>(project.joined_bounds as Bounds3 | null);
  const [weatherLocation, setWeatherLocation] = useState(project.weather_location);
  const [site, setSite] = useState<SiteState>(siteOf(project));
  const [inputRevisions, setInputRevisions] = useState<Record<MeshRole, number>>({ max_volume: 0, test_surfaces: 0, context: 0, terrain: 0 });
  const [weatherFileRevision, setWeatherFileRevision] = useState(0);
  const weatherFileRevisionNow = useRef(0);
  const [weatherFileChange, setWeatherFileChange] = useState<WeatherFileChange | null>(null);
  // The hemisphere of the last site the project had with seasons (typed, or its weather file's), kept across a removal and across a
  // site within the tropics or without a latitude: what the period was likely chosen for.
  const hemisphereOfLastSite = useRef<Hemisphere>(hemisphereOfLatitude(project.site_location?.latitude ?? null));

  const [source, setSourceState] = useState<MaxVolumeSource | null>(null);
  const [sites, setSites] = useState<Site[]>([]);
  const [overlaps, setOverlaps] = useState<SiteOverlap[]>([]);
  const [heights, setHeightsState] = useState<Heights>(NO_HEIGHTS);
  // A step of the sites' undo: the sites and Develop's rules per site as they were, so an undone deletion brings its rules back
  const [undoStack, setUndoStack] = useState<SitesStep[]>([]);
  const [redoStack, setRedoStack] = useState<SitesStep[]>([]);
  const [refusal, setRefusal] = useState<string | null>(null);
  useEffect(() => {
    let stale = false;
    getSites(token, project.name).then((reply) => {
      if (stale) return;
      setSourceState(reply.source);
      setSites(reply.sites as Site[]);
      setOverlaps(reply.overlaps ?? []);
      setHeightsState(heightsOf(reply.heights));
    }).catch((error) => {
      // Lost access is reported; another failure leaves the project on its mesh files, as before sites
      if (!stale && !reportServiceProblem(error, onServiceProblem)) setSourceState("mesh");
    });
    return () => {
      stale = true;
    };
  }, [token, project.name, onServiceProblem]);

  const origin = joinedBounds === null ? NO_SHIFT : localOrigin(joinedBounds);
  const fromSites = source === "sites";
  const maxVolume = useInputGeometry("max_volume", fromSites ? (joinedBounds === null ? [] : MAX_VOLUME_FILE) : files.max_volume, origin,
                                     inputRevisions.max_volume, onInputsLoaded, fromSites ? () => joinedMaxVolumeUrl(project.name) : undefined);
  const hasBase = source === "sites" ? sites.some((site) => baseHeightOf(site, heights) !== null)
    : source === "mesh" && (heights.base.value ?? 0) > 0 && files.max_volume.length > 0;     // 0 is no lower limit, as none is
  const baseVolume = useInputGeometry("max_volume", hasBase ? BASE_VOLUME_FILE : [], origin, inputRevisions.max_volume, () => {},
                                      () => baseVolumeUrl(project.name));
  const testSurfaces = useInputGeometry("test_surfaces", files.test_surfaces, origin, inputRevisions.test_surfaces, onInputsLoaded);
  const contextMesh = useInputGeometry("context", files.context, origin, inputRevisions.context, onInputsLoaded);
  const terrain = useInputGeometry("terrain", files.terrain, origin, inputRevisions.terrain, onInputsLoaded);

  // The drawn context blocks: read at open, saved whole; their mesh is fetched again after each save.
  const [blocks, setBlocks] = useState<Site[]>([]);
  const [blocksHaveMesh, setBlocksHaveMesh] = useState(false);
  const [blocksRevision, setBlocksRevision] = useState(0);
  const [blocksUndo, setBlocksUndo] = useState<Site[][]>([]);
  const [blocksRedo, setBlocksRedo] = useState<Site[][]>([]);
  const [blocksRefusal, setBlocksRefusal] = useState<string | null>(null);
  useEffect(() => {
    let stale = false;
    getContextBlocks(token, project.name).then((reply) => {
      if (stale) return;
      setBlocks(reply.blocks as Site[]);
      setBlocksHaveMesh(reply.has_mesh);
    }).catch((error) => {
      if (!stale) reportServiceProblem(error, onServiceProblem);
    });
    return () => {
      stale = true;
    };
  }, [token, project.name, onServiceProblem]);
  const contextBlocksMesh = useInputGeometry("context", blocksHaveMesh ? CONTEXT_BLOCKS_FILE : [], origin, blocksRevision, onInputsLoaded,
                                             () => contextBlocksMeshUrl(project.name));

  const [removal, setRemoval] = useState<Removal | null>(null);
  const [removedCount, setRemovedCount] = useState(0);
  const readRemovedCount = () => {
    getRemovedInputs(token, project.name).then((reply) => setRemovedCount(reply.count)).catch(() => {});    // the line just stays as it was
  };
  useEffect(() => {
    let stale = false;
    getRemovedInputs(token, project.name).then((reply) => {
      if (!stale) setRemovedCount(reply.count);
    }).catch(() => {});
    return () => {
      stale = true;
    };
  }, [token, project.name]);

  const applyFilesReply = (reply: InputFilesReply) => {
    setFiles((current) => ({ ...current, [reply.role]: reply.files }));
    setJoinedBounds(reply.joined_bounds as Bounds3 | null);
    setWeatherLocation(reply.weather_location);
    setSite(siteOf(reply));
    if (reply.role === "weather") {
      weatherFileRevisionNow.current += 1;
      setWeatherFileRevision(weatherFileRevisionNow.current);
    } else {
      setInputRevisions((current) => ({ ...current, [reply.role]: current[reply.role as MeshRole] + 1 }));
    }
  };
  // A weather file added or replaced: the notice over the criterion's settings is about it and the period the form shows now (a
  // later one replaces it). Its hemisphere is the site's, which a typed location keeps as it was.
  const noteNewWeatherFile = (reply: InputFilesReply) => {
    const shownForm = currentForm();
    const readsPeriod = modes.find((candidate) => candidate.name === shownForm.mode)?.needs_period ?? false;
    const newHemisphere = seasonsOfLatitude(reply.site_location?.latitude ?? null);
    setWeatherFileChange({
      cause: "weather_file", weatherFileRevision: weatherFileRevisionNow.current, location: reply.weather_location,
      previousHemisphere: hemisphereOfLastSite.current, newHemisphere, periodBefore: analysisPeriodOf(shownForm, readsPeriod),
    });
    if (newHemisphere !== null) hemisphereOfLastSite.current = newHemisphere;
  };
  // The site's location changed by what was saved (a location typed, or the file's taken again): the notice comes when its latitude
  // is in the other hemisphere from the site's before, within this session.
  const noteNewSiteLocation = (location: SiteLocationReply | null) => {
    const newHemisphere = seasonsOfLatitude(location?.latitude ?? null);
    if (newHemisphere === null) return;
    const previousHemisphere = hemisphereOfLastSite.current;
    hemisphereOfLastSite.current = newHemisphere;
    if (newHemisphere === previousHemisphere) return;
    const shownForm = currentForm();
    const readsPeriod = modes.find((candidate) => candidate.name === shownForm.mode)?.needs_period ?? false;
    setWeatherFileChange({
      cause: "location", weatherFileRevision: weatherFileRevisionNow.current, location: null, previousHemisphere, newHemisphere,
      periodBefore: analysisPeriodOf(shownForm, readsPeriod),
    });
  };
  const afterInputsChanged = (role: InputRole) => {
    refreshStageStatus();
    // The grid follows the maximum volume; a save of the unchanged shared settings brings its new plan.
    if (role === "max_volume") sharedForm.dispatch({ type: "values_changed", values: {} });
    // The service builds the picked sets again from the new context: their faces, counts and what they lost are read again
    if (role === "context" && files.test_surfaces.length > 0) reloadRoles(["test_surfaces"]);
  };

  const addFilesOneByOne: AddInputFiles = async (role, chosenFiles) => {
    setRemoval(null);
    const problems: string[] = [];
    const namesBefore = new Set(files[role].map((stored) => stored.name));
    for (const file of chosenFiles) {
      try {
        const reply = await addInput(token, project.name, role, file);
        applyFilesReply(reply);
        for (const stored of reply.files) {
          if (namesBefore.has(stored.name)) continue;
          namesBefore.add(stored.name);
          onFileAdded?.(role, stored.name);
        }
        if (role === "weather") noteNewWeatherFile(reply);
      } catch (error) {
        if (reportServiceProblem(error, onServiceProblem)) {
          break;
        }
        problems.push(inputProblemText(error, file.name));
      }
    }
    if (problems.length < chosenFiles.length) afterInputsChanged(role);
    return problems;
  };

  const removeFileAndApply: RemoveInputFile = async (role, fileName, dropTargetPicks) => {
    const name = files[role].find((file) => file.name === fileName)?.shown_name ?? fileName;
    // The weather file gives the location now: the service keeps it as typed values, which the undo gives back to the file.
    const locationFromFile = role === "weather" && site.location?.source === "weather_file";
    try {
      const reply = await removeInput(token, project.name, role, fileName, dropTargetPicks);
      applyFilesReply(reply);
      const kept = reply.site_location;
      const keptLocation = locationFromFile && kept?.source === "typed"
        ? { latitude: kept.latitude, longitude: kept.longitude, time_zone: kept.time_zone } : null;
      setRemoval(reply.kept_as ? { role, fileName, name, keptAs: reply.kept_as, keptLocation } : null);
      readRemovedCount();
      if (role === "weather") {
        setWeatherFileChange(null);         // the notice was about the file removed
        keepLocationOfRemovedFile(reply);
      }
      afterInputsChanged(role);
      return null;
    } catch (error) {
      reportServiceProblem(error, onServiceProblem);
      return inputProblemText(error, fileName);
    }
  };
  const undoRemoval = async (undone: Removal): Promise<string | null> => {
    try {
      const reply = await restoreRemovedInput(token, project.name, undone.role, undone.keptAs, undone.fileName);
      applyFilesReply(reply);
      setRemoval(null);
      readRemovedCount();
      if (undone.role === "weather") noteNewWeatherFile(reply);
      if (undone.keptLocation !== null) giveLocationBackToFile(undone.keptLocation);
      afterInputsChanged(undone.role);
      return null;
    } catch (error) {
      reportServiceProblem(error, onServiceProblem);
      return inputProblemText(error, undone.name);
    }
  };
  const lastRemoval: LastRemoval | null = removal === null ? null
    : { role: removal.role, name: removal.name, undo: () => followedInputChange(undoRemoval(removal)) };
  const showRemovedFiles = async (): Promise<string | null> => {
    try {
      await openRemovedInputsFolder(token, project.name);
      return null;
    } catch (error) {
      reportServiceProblem(error, onServiceProblem);
      return failureTextOf(error);
    }
  };
  // The app waits for these before a rename, reset or delete of the project (waitForInputChanges).
  const addFiles: AddInputFiles = (role, chosenFiles) => followedInputChange(addFilesOneByOne(role, chosenFiles));
  const removeFile: RemoveInputFile = (role, fileName, dropTargetPicks) => followedInputChange(removeFileAndApply(role, fileName, dropTargetPicks));
  const storeTestSurfaceFiles = (stored: InputFileInfo[]) => {
    setFiles((current) => ({ ...current, test_surfaces: stored }));
    setInputRevisions((current) => ({ ...current, test_surfaces: current.test_surfaces + 1 }));
  };
  const reloadRoles = (roles: string[]) => {
    for (const role of roles) {
      if (role === "weather") {
        weatherFileRevisionNow.current += 1;
        setWeatherFileRevision(weatherFileRevisionNow.current);
        continue;
      }
      getInputFiles(token, project.name, role).then((stored) => {
        setFiles((current) => ({ ...current, [role]: stored }));
        setInputRevisions((current) => ({ ...current, [role]: current[role as MeshRole] + 1 }));
      }).catch(onServiceProblem);
      if (role === "max_volume") sharedForm.dispatch({ type: "values_changed", values: {} });     // the new grid plan, as after an upload
    }
    // The bounds of the maximum volume and the weather file's place are in the project's detail only.
    if (roles.includes("weather") || roles.includes("max_volume")) {
      getProject(token, project.name).then((detail) => {
        setJoinedBounds(detail.joined_bounds as Bounds3 | null);
        setWeatherLocation(detail.weather_location);
        setSite(siteOf(detail));
        if (roles.includes("weather")) keepLocationOfRemovedFile(detail);
      }).catch(onServiceProblem);
    }
  };
  const refreshSite = () => {
    getProject(token, project.name).then((detail) => {
      setSite(siteOf(detail));
      noteNewSiteLocation(detail.site_location);
    }).catch(onServiceProblem);
  };
  // A weather file removed while the location came from it: the service keeps the file's location as typed values (the site has not
  // moved because a file left), and the form takes them, so it shows them and a later weather file does not take the location over.
  // The time zone is marked as the file's, as the service marks it: it follows a new longitude.
  const keepLocationOfRemovedFile = (detail: Pick<ProjectDetail, "site_location" | "weather_location">) => {
    const kept = detail.site_location;
    if (kept === null || kept.source !== "typed" || detail.weather_location !== null) return;
    const shown = currentForm();
    const values = { latitude: kept.latitude, longitude: kept.longitude, time_zone: kept.time_zone };
    if (Object.entries(values).every(([name, value]) => shownValue(shown, name) === value)) return;
    sharedForm.dispatch({ type: "values_changed", values: { ...values, time_zone_origin: kept.time_zone_origin } });
  };
  // The undo of that removal: while the form still holds exactly the location kept from the file, the three go back to null, so the
  // location comes from the file again (the switch is on) and what depends on the sun (the typical building's weights, Simulate's
  // results) is not out of date for the same sun. A location changed in between is the user's and stays typed.
  const giveLocationBackToFile = (kept: LocationValues) => {
    const shown = currentForm();
    if (!LOCATION_SETTINGS.every((name) => shownValue(shown, name) === kept[name])) return;
    sharedForm.dispatch({ type: "values_changed", values: { latitude: null, longitude: null, time_zone: null, time_zone_origin: "typed" } });
  };

  const applySitesReply = (reply: SitesReply) => {
    setSourceState(reply.source);
    setSites(reply.sites as Site[]);
    setOverlaps(reply.overlaps ?? []);
    setHeightsState(heightsOf(reply.heights));
    setJoinedBounds(reply.joined_bounds as Bounds3 | null);
    setInputRevisions((current) => ({ ...current, max_volume: current.max_volume + 1 }));
  };
  // A change of the sites: shown at once, then stored; a refusal brings back what was shown before
  const shownSiteRules = () => (shownValue(currentForm(), "site_rules") as SiteRulesByName | null) ?? null;
  // *rulesOfNext*: the rules that go with *next* (an undo or redo step's); without, the rules follow the change
  const storeSites = async (next: Site[], previous: Site[], rulesOfNext?: SiteRulesByName | null): Promise<string | null> => {
    setSites(next);
    setRefusal(null);
    try {
      applySitesReply(await followedInputChange(saveSites(token, project.name, next)));
      // Develop's rules per site are stored by name: they follow a rename and leave with a deleted site (site_rules_following.ts)
      const rules = shownSiteRules();
      const followedRules = rulesOfNext !== undefined ? rulesOfNext : siteRulesAfterSitesChange(rules, previous, next);
      if (source === "sites") afterInputsChanged("max_volume");
      if (followedRules !== rules) sharedForm.dispatch({ type: "values_changed", values: { site_rules: followedRules } });
      return null;
    } catch (error) {
      if (reportServiceProblem(error, onServiceProblem)) return null;
      setSites(previous);
      const reason = failureTextOf(error);
      setRefusal(reason);
      return reason;
    }
  };
  const saveSitesUndoable = async (next: Site[]) => {
    const previous = sites;
    const previousRules = shownSiteRules();
    const refused = await storeSites(next, previous);
    if (refused === null) {
      setUndoStack((stack) => [...stack.slice(-(UNDO_DEPTH - 1)), { sites: previous, rules: previousRules }]);
      setRedoStack([]);
    }
    return refused;
  };
  const undo = () => {
    if (!undoStack.length) return;
    const previous = undoStack[undoStack.length - 1];
    const current = { sites, rules: shownSiteRules() };
    setUndoStack((stack) => stack.slice(0, -1));
    setRedoStack((stack) => [...stack, current]);
    void storeSites(previous.sites, current.sites, previous.rules);
  };
  const redo = () => {
    if (!redoStack.length) return;
    const next = redoStack[redoStack.length - 1];
    const current = { sites, rules: shownSiteRules() };
    setRedoStack((stack) => stack.slice(0, -1));
    setUndoStack((stack) => [...stack, current]);
    void storeSites(next.sites, current.sites, next.rules);
  };
  // A change of the blocks: shown at once, then stored; a refusal brings back what was shown before
  const storeBlocks = async (next: Site[], previous: Site[]): Promise<string | null> => {
    setBlocks(next);
    setBlocksRefusal(null);
    try {
      const reply = await followedInputChange(putContextBlocks(token, project.name, next));
      setBlocks(reply.blocks as Site[]);
      setBlocksHaveMesh(reply.has_mesh);
      setBlocksRevision((revision) => revision + 1);
      afterInputsChanged("context");
      return null;
    } catch (error) {
      if (reportServiceProblem(error, onServiceProblem)) return null;
      setBlocks(previous);
      const reason = failureTextOf(error);
      setBlocksRefusal(reason);
      return reason;
    }
  };
  const saveBlocksUndoable = async (next: Site[]) => {
    const previous = blocks;
    const refused = await storeBlocks(next, previous);
    if (refused === null) {
      setBlocksUndo((stack) => [...stack.slice(-(UNDO_DEPTH - 1)), previous]);
      setBlocksRedo([]);
    }
    return refused;
  };
  const undoBlocks = () => {
    if (!blocksUndo.length) return;
    const previous = blocksUndo[blocksUndo.length - 1];
    setBlocksUndo((stack) => stack.slice(0, -1));
    setBlocksRedo((stack) => [...stack, blocks]);
    void storeBlocks(previous, blocks);
  };
  const redoBlocks = () => {
    if (!blocksRedo.length) return;
    const next = blocksRedo[blocksRedo.length - 1];
    setBlocksRedo((stack) => stack.slice(0, -1));
    setBlocksUndo((stack) => [...stack, blocks]);
    void storeBlocks(next, blocks);
  };

  const setSource = async (next: MaxVolumeSource) => {
    try {
      applySitesReply(await followedInputChange(setMaxVolumeSource(token, project.name, next)));
      afterInputsChanged("max_volume");
    } catch (error) {
      reportServiceProblem(error, onServiceProblem);
    }
  };

  const setHeights = async (next: Heights): Promise<string | null> => {
    const previous = heights;
    setHeightsState(next);
    try {
      applySitesReply(await followedInputChange(storeHeights(token, project.name, next)));
      afterInputsChanged("max_volume");
      return null;
    } catch (error) {
      if (reportServiceProblem(error, onServiceProblem)) return null;
      setHeightsState(previous);
      return failureTextOf(error);
    }
  };

  return {
    sites: { source, sites, overlaps, save: saveSitesUndoable, setSource, heights, setHeights, undo, redo, canUndo: undoStack.length > 0, canRedo: redoStack.length > 0, refusal },
    files, joinedBounds, origin,
    weather: { location: weatherLocation, site, refreshSite, fileRevision: weatherFileRevision, fileChange: weatherFileChange,
               setFileChange: setWeatherFileChange },
    inputRevisions, addFiles, removeFile, lastRemoval, removedFiles: { count: removedCount, show: showRemovedFiles }, storeTestSurfaceFiles, reloadRoles, followedInputChange, inputChangesUnderWay, waitForInputChanges,
    meshes: { max_volume: maxVolume, test_surfaces: testSurfaces, context: contextMesh, terrain }, baseVolume,
    contextBlocks: { blocks, save: saveBlocksUndoable, undo: undoBlocks, redo: redoBlocks, canUndo: blocksUndo.length > 0, canRedo: blocksRedo.length > 0,
                     refusal: blocksRefusal },
    contextBlocksMesh,
  };
}
