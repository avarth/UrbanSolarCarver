// The texts of the interface, in one place. A text that takes values is a function.
// Texts that the engine writes (a file that cannot be read, why Warp cannot run, the message of a failed run) are shown as the
// engine gives them and have no entry here. A unit follows its number after a no-break space (\u00a0), as in format_numbers.ts.
import { formattedNumber, formatPercent, groupedDigits, withUnit } from "./format_numbers";

// The words for an input role inside a sentence.
const INPUT_ROLE_WORDS: Record<string, string> = {
  max_volume: "maximum volume", test_surfaces: "test surface", context: "context", terrain: "terrain", weather: "weather file",
};

const MONTH_ABBREVIATIONS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

// What the sky patch weights of each weighted mode measure, for the sky dome legend, with their unit: the energy from a
// patch per square metre facing it (Solar energy, Solar heating), or the patch's share of its sky (Daylight, Night cooling).
const SKY_PATCH_WEIGHT_OF_MODE: Record<string, string> = {
  irradiance: "Solar energy from each sky patch, kWh/m²",
  benefit: "Useful solar heat from each sky patch, kWh/m²",
  daylight: "Share of the overcast sky in each patch",
  radiative_cooling: "Share of the night sky cooling in each patch",
};

// What a study's sky dome shows for each metric (Simulate's Layers menu): the value each patch carried in its last result.
const STUDY_SKY_PATCH_VALUE_OF_METRIC: Record<string, string> = {
  solar_energy: "Solar energy from each sky patch, kWh/m²",
  useful_solar_energy: "Useful solar gains from each sky patch, kWh/m²",
  sky_component: "Share of the overcast sky in each patch",
  cooling_sky: "Share of the night sky cooling in each patch",
  sky_view: "Share of the sky in each patch",
  sky_exposure: "Share of the sky in each patch",
};

// What the score of a voxel measures in each mode, for the histogram axis and the kept voxels legend. The unit is
// the engine's (mode_registry score_unit, in the score points): m²·h, kWh, or m² of fully hidden sky.
const SCORE_OF_MODE: Record<string, string> = {
  "time-based": "Shade each voxel casts",
  irradiance: "Solar energy each voxel blocks",
  benefit: "Useful solar heat each voxel blocks",
  daylight: "Overcast sky each voxel hides",
  view: "View each voxel hides",
  radiative_cooling: "Night sky cooling each voxel hides",
};

/** The dates of a period: "21 Dec", "21 to 22 Dec" (one month written once), "1 Oct to 30 Apr", "22 Dec to 21 Dec". */
function periodDatesInWords(startMonth: number, startDay: number, endMonth: number, endDay: number): string {
  const endDate = `${endDay} ${MONTH_ABBREVIATIONS[endMonth - 1]}`;
  if (startMonth === endMonth && startDay === endDay) return endDate;
  return startMonth === endMonth && startDay < endDay ? `${startDay} to ${endDate}` : `${startDay} ${MONTH_ABBREVIATIONS[startMonth - 1]} to ${endDate}`;
}

/** "12-21" (month and day) as "21 Dec". */
export function dayAndMonth(monthDay: string): string {
  const [month, day] = monthDay.split("-").map(Number);
  return `${day} ${MONTH_ABBREVIATIONS[month - 1]}`;
}

/** A moment in this computer's time zone as "17 Oct 2026, 09:05". */
export function dateAndTime(moment: Date): string {
  const twoDigits = (value: number) => String(value).padStart(2, "0");
  return `${moment.getDate()} ${MONTH_ABBREVIATIONS[moment.getMonth()]} ${moment.getFullYear()}, ${twoDigits(moment.getHours())}:${twoDigits(moment.getMinutes())}`;
}

/** ["10", "12", "14"] as "10, 12 and 14". */
export function listedWithAnd(items: string[]): string {
  return items.length <= 1 ? items.join("") : `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;
}

/** A text in which a command is shown as code. */
export type MessagePart = string | { code: string };

export function plainText(parts: MessagePart[]): string {
  return parts.map((part) => (typeof part === "string" ? part : part.code)).join("");
}

/** A label inside a sentence: its first letter in lower case unless it starts an acronym or a unit, the rest as it is
 *  ("Floor area ratio (FAR)" as "floor area ratio (FAR)", "U of the walls" and "FAR" as they are). */
export function inSentence(label: string): string {
  return String(label).replace(/^(\p{Lu})(?=\p{Ll})/u, (first) => first.toLowerCase());
}

/** 2nd, 3rd, 22nd, 11th: an English ordinal. */
function ordinalOf(value: number): string {
  const tens = value % 100;
  const suffix = tens >= 11 && tens <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[value % 10] ?? "th";
  return `${value}${suffix}`;
}

export const messages = {
  // Top bar and start screen
  productName: "Urban Solar Carver",
  versionLine: (version: string) => `Version ${version}`,
  // The ? menu of the top bar and the About dialog
  helpMenu: "Help",
  documentation: "Documentation",
  reportIssue: "Report an issue",
  aboutProduct: "About Urban Solar Carver",
  about: "About",
  closeAbout: "Close About",
  aboutPurpose: "Generates the maximum developable volume under multiple environmental performance criteria.",
  aboutLinks: "Links",
  aboutGitHub: "GitHub",
  aboutZenodo: "Zenodo",
  aboutAuthorHeading: "Author",
  aboutOrcid: "ORCID",
  aboutCiteHeading: "Cite the article",
  copyCitation: "Copy citation",
  citationCopied: "Copied",
  aboutLicenseLead: "Free software under",
  aboutBuiltWith: (names: string) => `Built with ${names}.`,
  aboutDevice: (device: string) => `Running on ${device}`,
  backToProjects: "Back to projects",
  startScreenHeading: "Projects",
  darkTheme: "Dark theme",
  switchToDarkTheme: "Switch to the dark theme",
  switchToLightTheme: "Switch to the light theme",
  workspaceModeLabel: "Workspace mode",
  workspaceModes: { inputs: "Inputs", design: "Envelope", develop: "Develop", simulate: "Simulate", outputs: "Outputs" },
  // A mode of the switch that holds settings to fix, as a screen reader hears it: "Outputs, 1 setting to fix"
  modeWithFixes: (modeName: string, count: number) => `${modeName}, ${messages.settingsToFix(count)}`,

  // Simulate: the studies panel over the 3D view, a study's popover and Run
  studiesTitle: "Studies",
  studiesShownOnView: "Show",
  studiesShownOnViewHint: "Show the selected study's results in the 3D view",
  addStudy: "Add study",
  addStudyMenuTitle: "New study",
  metricNeedsWeatherFile: "Add a weather file in Inputs",
  // A metric that reads only the sun positions (Sun hours) asks for the location, which a typed one or a weather file gives
  metricNeedsLocation: "Set the location in Inputs",
  metricOption: (label: string, unit: string) => `${label} (${unit})`,
  // Under a metric whose Envelope criterion has another name (Useful solar gains, Solar heating): the same quantity in both workspaces
  metricCriterionName: (criterionName: string) => `Called ${criterionName} in Envelope`,
  // The menu of Add study: the kinds of study of sun and of sky, the two kinds of view study, and the fold of the criteria
  addSolarStudy: { sun: "Sun", sky: "Sky" },
  addSolarStudyHint: { sun: "Sun hours, solar energy, useful solar gains", sky: "Sky view factor, sky exposure, overcast sky, cooling sky" },
  sameAsCriterion: "Same as a criterion",
  addViewStudies: "Views",
  addViewStudiesHint: "Open view, distant features in view",
  addViewStudy: { surfaces: "From test surfaces", building: "From the new building" },
  // The name Ladybug's View Percent component gives the same measure, under a view metric
  metricLadybugName: (name: string) => `View Percent: ${name}`,
  // Open view is one metric with a range of directions, which the service lists as three
  viewOpen: "Open view",
  viewRange: "Range",
  viewRanges: { view_band: "30° above and below the horizon", view_horizontal: "Horizontal", view_sphere: "All directions" } as Record<string, string>,
  // Where a view study looks from (viewer/viewpoint.ts): chosen by the user, in the settings of the study and on its result card
  viewpointLabel: "View from",
  viewpoints: { standing: "Standing person", surface: "Facade or window" } as Record<string, string>,
  viewpointHints: { standing: "From eye height above the surface, in all directions. For ground, terraces and flat roofs.",
                    surface: "From the surface itself, only in front of it. For facades and windows." } as Record<string, string>,
  // The project's numbers behind View from, in its tooltip in a study and in a criterion
  standingPersonLine: (height: string, slope: string) => `Current values: person height ${height}, slope limit ${slope}°. Change them in Project settings, under View settings.`,
  // The name of the slope limit in the report, where no View settings heading says which slope limit it is
  viewSlopeLimitInReport: "View slope limit",
  viewpointChoose: "Choose Standing person, or Facade or window, to run this study.",
  viewpointLine: { standing: (height: string) => `Standing person, eye height ${height}`, surface: () => "Facade or window, directions in front of the surface" } as Record<string, (height: string) => string>,
  viewpointLegend: { standing: "standing person", surface: "facade or window" } as Record<string, string>,
  viewUnsuitable: {
    standing: (percent: string, slope: string, included: boolean) =>
      (included ? `The results include surfaces steeper than ${slope}° (${percent} of the area), where a person cannot stand.`
        : `${percent} of the area is excluded, because it is steeper than ${slope}° and a person cannot stand on it.`),
    surface: (percent: string, slope: string, included: boolean) =>
      (included ? `The results include surfaces within ${slope}° of horizontal (${percent} of the area), which are too flat for a facade or window.`
        : `${percent} of the area is excluded, because it is within ${slope}° of horizontal and too flat for a facade or window.`),
  } as Record<string, (percent: string, slope: string, included: boolean) => string>,
  aboutPercent: (percent: string, startsSentence: boolean) => `${startsSentence ? "About" : "about"} ${percent}`,
  viewNoneSuitable: {
    standing: (slope: string) => `There is no result, because every surface is steeper than ${slope}° and a person cannot stand on it. Choose Facade or window, or include these surfaces.`,
    surface: (slope: string) => `There is no result, because every surface is within ${slope}° of horizontal and too flat for a facade or window. Choose Standing person, or include these surfaces.`,
  },
  viewIncludeUnsuitable: { standing: "Include steep surfaces", surface: "Include flat surfaces" } as Record<string, string>,
  viewUnsupportedSlope: (percent: string) =>
    `${percent} of the area is sloped and has no terrain or building under it. The slope itself does not block the view there, so these values are too high.`,
  // The rules and tolerances of a view study's calculation, as names and values: under its result, and in a table of the report
  viewMethodTitle: "Calculation settings",
  viewMethod: {
    fromPerson: (height: string) => ["Origin of the view", `${height} above each test point, all directions`],
    fromSurface: (offset: string) => ["Origin of the view", `${offset} in front of each test point, directions in front of the surface only`],
    directions: (count: string) => ["Directions tested", `${count} per test point`],
    highest: { standing: ["Unobstructed open view", "100\u00a0%"],
               surface: ["Unobstructed open view", "50\u00a0% for a vertical facade, because half of the directions are behind it"] } as Record<string, [string, string]>,
    suitable: (slope: string) => ["View slope limit", `${slope}°. Surfaces up to this slope suit a standing person, and steeper surfaces suit a facade or window.`],
    spacing: (spacing: string) => ["Test point spacing", `About ${spacing}. All points have equal weight in the averages.`],
    downward: (degrees: string) => ["Faces not measured", `Faces of buildings and context that point down, within ${degrees}° of vertical`],
    ground: (slope: string) => ["Ground", `Surfaces within ${slope}° of horizontal. Ground under a building or a neighbor is excluded.`],
    neighborRoof: (reach: string) => ["Roofs of neighbors", `Surfaces within ${reach} of a neighbor's roof are treated as part of that roof and are not excluded.`],
    skin: (tolerance: string, ofVoxels: boolean) => ["Surface tolerance", `Test points up to ${tolerance} inside the new building are treated as points on its surface${ofVoxels ? ", because its faces follow the voxels" : ""}.`],
    belowHorizon: ["Below the horizon", "Treated as open, because the project has no terrain"],
    featureCells: (width: string, height: string, lines: string) => ["Distant feature cells", `${width}° by ${height}°, with ${lines} lines of sight in each`],
    rayLength: (length: string) => ["Obstacle distance", `Obstacles up to ${length} away are checked.`],
  } satisfies Record<string, [string, string] | Record<string, [string, string]> | ((...values: never[]) => [string, string])>,
  metricNeedsDistantFeature: "Draw a distant feature first",
  viewMetricUnavailableOption: (label: string) => `${label}, draw a distant feature first`,
  metricUnavailableOption: (label: string, sunPositionOnly: boolean) =>
    `${label}, needs ${sunPositionOnly ? "the location" : "a weather file"} (Inputs)`,
  runStudies: "Run",
  // Run under the studies: with several studies it says how many it runs (those not run yet or out of date)
  runAllStudies: (count: number) => (count > 0 ? `Run all (${count})` : "Run all"),
  runSelectedStudy: "Run selected",
  runSelectedStudyHint: (name: string) => `Run only the study ${name}`,
  studyUpToDate: "The study is up to date",
  studiesUpToDate: "Every study is up to date",
  nothingToRun: (waiting: number) => `Nothing to run. ${waiting === 1 ? "1 study cannot run yet. See the reason under its name." : `${waiting} studies cannot run yet. See the reason under each name.`}`,
  studySettingsOf: (studyName: string) => `${studyName} settings`,
  studyName: "Name",
  studyMetric: "Metric",
  studyMoreSettings: "More settings",
  // A study's surfaces are "study surfaces", apart from the criteria's test surfaces: its files and the project's surfaces it samples.
  studySurfaces: "Study surfaces",
  studyNoSurfaceFiles: "No study surface files yet",
  addStudySurfaces: "Add study surfaces",
  studySurfacesFrom: { context: "Context", ground: "Ground" } as Record<string, string>,
  studySurfacesFromHint: { context: "The surfaces of the context, except their undersides",
                           ground: "A flat disc of ground around the site, at the base of the maximum volume" } as Record<string, string>,
  studyGroundOnTerrainHint: "The terrain around the site, within the circle of the compass",
  // What the report says the ground of a study was
  studyGroundMeasured: (onTerrain: boolean) => (onTerrain ? "Terrain around the site" : "Flat ground"),
  // The same in the line of a study's row: "the massing, facades.obj, the context".
  studyMeasuredOn: (surfaces: string) => `On ${surfaces}`,
  studySurfacesFromInLine: { context: "the context", ground: "the ground" } as Record<string, string>,
  studyNeedsSurroundingsFiles: "Add context files in Inputs first",
  useFileOfProject: "Use a project file",
  deleteStudy: "Delete study",
  closeStudySettings: "Close",
  designRunInProgress: "A carving run is in progress",
  simulationInProgress: "A simulation is in progress",
  // What a study stands on the plot (its "geometry" setting), and whether it samples the faces of it.
  studyStands: { none: "Empty site", max_volume: "Maximum volume", base_volume: "Base volume", envelope: "Envelope", massing: "Massing" } as Record<string, string>,
  studyAccountFor: "Built on the site",
  studyAccountForHint: "The building on the site during the study. The context and the terrain are always included.",
  buildGeometryFirst: { envelope: "Build the envelope first, in Envelope", massing: "Build the massing in Develop", base_volume: "Set a base height in Project settings" } as Record<string, string>,
  studySimulateGeometryHint: "Adds test points on its own facades and roofs",
  nothingToSimulate: "Nothing is built on the site",
  studyQuick: "Quick calculation",
  studyQuickHint: "On: uses a sample of the days (about 240 sun positions at most) and takes about a second. Off: uses every day of the period.",
  resultQuick: (step: number) => `Quick calculation from every ${ordinalOf(step)} day`,
  studyNoTestSurfaceFiles: "No test surface files yet. Add them in Inputs.",
  studyStandWaiting: (stand: string, reason: string) => `${stand} (${String(reason).replace(/^./, (first) => first.toLowerCase())})`,
  // In the line of a study's row: "the massing, facades.obj, the context".
  studyStandInLine: { max_volume: "the maximum volume", base_volume: "the base volume", envelope: "the envelope", massing: "the massing" } as Record<string, string>,
  studySpacing: "Spacing (m)",
  studySpacingFromCarving: (spacing: string) => `${spacing}, same as in Envelope`,
  studySpacingHint: "Distance between test points, in meters. Leave it empty to use the same spacing as in Envelope.",
  studySpacingFollowsCarving: "Same as in Envelope",
  studySpacingReset: "Use the spacing of Envelope",
  duplicateStudy: "Duplicate study",
  // Colouring by the value (the default), or by each point's share of what it receives with nothing built on the plot (the no-build
  // value: the surroundings and terrain still block), between the two ends of the colour range.
  shareLegend: (label: string) => `${label}, share of the value on an empty site`,
  colourBy: "Color by",
  colourByShare: "Compared with empty site (%)",
  colourByValue: (unit: string) => `Value (${unit})`,
  rangeLow: "Low end of the color scale (target)",
  rangeHigh: "High end of the color scale",
  rangeEndHint: "Drag to change the limit. Values beyond it have the same color. Press Delete to reset.",
  resultCard: "Result",
  studyShownWhenRunEnds: "Shown when the run ends",
  studyWithoutResult: (reason: string | null) => `This study has no result yet. ${reason === null ? "Run it to see its values." : `${String(reason).replace(/\.$/, "")}.`}`,
  resultMeanIn: (unit: string) => `Mean (${unit})`,
  // The result card's blocks: the study's other surfaces, and the faces of its geometry, whole and by the way they face.
  // The card of a view study: what stands on the site in each case, and what its figures leave out
  viewCases: { without_context: "Without neighbors", none: "Empty site" } as Record<string, string>,
  viewColumns: { mean: "Mean", lost: "Reduction", atTarget: "At target" },
  // How the loss is spread over the surface, as a bar, and the button that shows where
  lossSpread: {
    heading: (stand: string) => `${stand} compared with the empty site`,
    large: (percent: string) => `${percent} loses over 20\u00a0%`,
    some: (percent: string) => `${percent} loses less`,
    unaffected: (percent: string) => `${percent} unaffected`,
    nothingBefore: (percent: string) => `${percent} already at 0`,
    barLabel: (parts: readonly string[]) => `Of the surface: ${parts.join(", ")}.`,
    showWhere: "Show where it loses over 20\u00a0%",
  },
  viewFacesAway: (percent: string) => `${percent} of the surface faces away from the features.`,
  viewOnNeighbors: "Surfaces facing up are not compared with the site without neighbors, because they include roofs of neighbors.",
  viewByFeature: "By distant feature",
  viewFeatureColumn: "Feature",
  resultSurroundings: "Study surfaces",
  resultBuilding: { max_volume: "The maximum volume", base_volume: "The base volume", envelope: "The envelope", massing: "The massing" } as Record<string, string>,
  // The row of all the faces of the building
  resultAllFaces: "All faces",
  resultCardMinimise: "Minimize the result",
  resultCardShow: "Show the result",
  resultFacings: { roof: "Roofs", N: "North", E: "East", S: "South", W: "West" } as Record<string, string>,
  resultFacingColumn: "Orientation",

  // The project report (Outputs): an HTML document for experts and decision makers.
  report: {
    title: (project: string) => `${project} report`,
    written: (date: string, version: string) => (version === "" ? date : `${date}, Urban Solar Carver ${version}`),
    runInProgress: "A run is in progress. The figures are from the last completed run.",
    outOfDate: "Out of date: settings have changed since this result was calculated.",
    noResult: "No result yet.",
    pageParts: ["Page ", " of "],
    contents: "Contents",
    figureNumber: (number: number) => `Figure ${number}.`,
    tableNumber: (number: number) => `Table ${number}.`,
    none: "None",
    notSet: "Not set",
    yes: "Yes",
    no: "No",
    all: "All",
    kept: "Kept",
    removed: "Removed",
    inUnit: (name: string, unit: string) => (unit === "" ? name : `${name}, ${unit}`),

    termsHeading: "Terms",
    termColumns: ["Term", "Definition"],
    terms: {
      voxel: (size: string) => ["Voxel", `Cube of ${size} into which the maximum volume is divided. Volumes are calculated by counting voxels.`],
      cutoff: ["Cutoff", "Voxel value above which a criterion removes the voxel."],
      balanceTemperature: ["Balance temperature", "Outdoor temperature below which a building needs heating. Sun is useful in the hours that are colder."],
      performance: ["Performance", "What reaches the test surfaces, as a percentage of what they would receive with the site empty."],
      viewKept: ["View kept", "Percentage of the view across the empty site that remains visible from the test surfaces."],
      far: ["FAR", "Floor area ratio: total floor area divided by site area."],
      gridModule: ["Grid module", "Square floor unit from which the storeys of the massing are built."],
      footprint: ["Footprint", "Ground area covered by the building. The percentage is its share of the site area."],
      emptySite: ["Empty site", "The site without a new building. Context and terrain remain."],
      withoutNeighbors: ["Without neighbors", "The empty site without the context buildings. Terrain remains."],
      mean: ["Mean", "Average over all test points of the measured surfaces."],
      reduction: ["Reduction", "Decrease of the mean, as a percentage of the mean on the empty site."],
      largeLoss: ["Loses over 20\u00a0%", "Percentage of the measured surface whose value is more than 20\u00a0% lower than on the empty site."],
      selfShading: ["Self-shading", "Shading of the building's facades and roofs by the building itself."],
    } satisfies Record<string, [string, string] | ((...values: never[]) => [string, string])>,
    // What each metric of Simulate measures, by its name (check_settings.py, CHECK_METRICS)
    metricDefinitions: {
      sun_hours: "Hours of direct sun on the surface during the period.",
      solar_energy: "Direct and diffuse solar energy received by the surface during the period, without ground reflection.",
      useful_solar_energy: "Solar energy received by the surface during the hours that need heating.",
      sky_component: "Light from an overcast sky (CIE) on the surface, as a percentage of the light on an unobstructed horizontal surface. The maximum for a vertical surface is about 40\u00a0%.",
      cooling_sky: "Potential for radiative cooling toward the clear night sky, as a percentage of that of an unobstructed horizontal surface.",
      sky_view: "Percentage of the surface's view taken by the sky, cosine-weighted: 100\u00a0% for an unobstructed horizontal surface, 50\u00a0% for an unobstructed wall.",
      sky_exposure: "Percentage of the sky dome visible from the surface: 100\u00a0% for an unobstructed horizontal surface, 50\u00a0% for an unobstructed wall.",
      view_band: "Percentage of the view between 30° below and 30° above the horizon that is unobstructed.",
      view_horizontal: "Percentage of the horizontal directions that are unobstructed.",
      view_sphere: "Percentage of all directions that are unobstructed.",
      view_features: "Percentage of the selected distant features that is visible.",
    } as Record<string, string>,

    inputHeading: "Input data",
    inputPicture: "Input geometry.",
    inputPictureFeatures: "Input geometry and distant features. Each colored band shows the direction of a feature as seen from the site.",
    surfaceSets: "Test surface sets and their areas.",
    maxVolume: "Maximum volume",
    drawnSites: (count: number) => `${count} drawn ${count === 1 ? "site" : "sites"}`,
    testSurfaces: "Test surfaces",
    context: "Context",
    contextIgnored: "excluded from the shading calculation",
    terrain: "Terrain",
    distantFeatures: "Distant features",
    weatherFile: "Weather file",
    location: "Location",
    siteColumns: ["Site", "Area", "Max height"],
    sitesTable: "Drawn sites.",
    criteriaHeading: "Criteria",
    criteriaColumns: ["Criterion", "Mode", "Test surfaces", "Period or setting", "Carving rule"],
    criteriaTable: "Carving criteria, in order of application.",
    switchedOff: "Switched off",

    envelopeHeading: "Carved envelope",
    envelope: "Carved envelope",
    envelopeShare: (share: string) => `Carved envelope, ${share} of the maximum volume`,
    envelopeNotBuilt: "The envelope has not been built.",
    envelopePicture: "Carved envelope (white) within the maximum volume (dashed outline).",
    stepsHeading: "Volume removed by each criterion",
    stepColumns: ["Criterion", "Volume before", "Removed", "Kept", "Share kept"],
    stepsTable: "Volume before and after each criterion.",
    performanceRequired: "Performance required",
    performanceReached: "Performance reached",
    after: (criterion: string) => `After ${criterion}`,
    volumeCaption: "Volume remaining after each criterion. The colored end of each bar is the volume removed by that criterion.",
    // The chain of criteria drawn as a process (report_charts.chainCharts): its caption, the names of the column before the criteria
    // and of the one after them, and the lines of what a criterion's carving gives
    chain: {
      caption: "The criteria in order of application. Before each criterion: its carving rule, test surfaces and period or setting. After it: the volume kept and what the criterion keeps.",
      // A chain too long for one page goes on in a further drawing, under this caption
      captionContinued: "The criteria in order of application, continued.",
      inputs: "Set for the criterion",
      outputs: "After the criterion",
      ofMaxVolume: (share: string) => `${share} of the maximum volume`,
      performance: (share: string) => `Performance ${share}`,
      viewKept: (share: string) => `View kept ${share}`,
    },
    carvedPicture: "Volume removed by each criterion.",
    byCriterionHeading: "Results by criterion",
    volumeRemoved: "Volume removed",
    volumeKept: "Volume kept",
    rule: "Carving rule",
    cutoff: "Cutoff",
    volumeAxis: "Volume, m³",
    scoresCaption: (score: string) => `Volume by the ${inSentence(score)}. Voxels above the cutoff are removed.`,
    keptPicture: (score: string) => `Remaining volume, colored by the ${inSentence(score)}.`,
    keptPictureHeights: "Remaining volume, colored by the height of the highest test point whose view each voxel blocks.",
    compass: ["N", "E", "S", "W"],
    viewTable: "View visible from the test surfaces before and after carving.",
    viewBefore: "View before carving",
    viewKept: "View kept",
    viewLost: "View lost",
    viewByHeight: "View kept and lost, by height above the lowest test point.",
    viewCurve: (selected: string) => `View and volume kept for each value of the carving rule. Selected value: ${selected}.`,

    massingHeading: "Massing",
    massingLead: "The massing divides the carved envelope into storeys, within the floor area, coverage and height limits listed in the input data.",
    floorArea: (storeys: number) => `Floor area in ${storeys} ${storeys === 1 ? "storey" : "storeys"}`,
    farPermits: "Floor area permitted by FAR",
    massingPicture: "Proposed massing.",
    massingPictureStoreys: "Proposed massing. Storeys are shaded from light (ground floor) to dark (top storey).",
    massingParts: { form: "Massing", received: "Received from other sites", room: "Unused in the envelope", outside: "Permitted, outside the envelope" },
    massingRows: { rules: "Permitted by planning limits", envelope: "Maximum in the envelope", within: "Maximum in the envelope, within planning limits", form: "Massing",
                   room: "Unused in the envelope", received: "Received from other sites", outside: "Permitted, outside the envelope" } as Record<string, string>,
    massingTable: "Permitted, available and proposed floor area.",
    massingColumns: ["", "Floor area, m²", "Footprint, m²", "Storeys", "Height, m"],
    bySite: "Floor area by site.",
    byStorey: "Floor area by storey",
    storey: (number: number) => `Storey ${number}`,
    storeysCaption: "Floor area by storey.",
    options: "Alternative massings",
    optionsLead: (count: number) => `The same floor area can be stacked on a small footprint (vertical development) or laid out over a larger one (spread development). The ${count} alternatives below fit in the same envelope and respect the same limits.`,
    optionsAlike: "The alternative arrangements of the floor area, from a tall building on a small footprint to a lower one on a larger footprint, give nearly the same massing on this site.",
    optionsSelected: (name: string) => `The selected alternative, ${name}, is the massing shown in this report.`,
    optionsCaption: "Alternative massings at the same scale, with the floor area of each.",
    optionsTable: "Comparison of the alternative massings.",
    optionColumns: ["Alternative", "Floor area, m²", "Below FAR, m²", "Storeys", "Height", "Footprint"],
    selected: "Selected",

    studiesHeading: "Simulation studies",
    studiesLead: "The studies compare the selected surfaces with and without the new building.",
    // With a view study among them
    studiesLeadWithViews: "The studies compare the selected surfaces with and without the new building. Views from the new building are calculated on its own facades and roofs.",
    quantity: "Quantity",
    measuredOn: "Measured on",
    leftOut: "Excluded",
    withArea: (surfaces: string, area: string) => `${surfaces} (${area})`,
    builtOnSite: "Building on the site",
    period: "Period",
    target: "Target",
    counted: "Sun positions",
    studyPicture: (quantity: string, stand: string, empty: boolean) => `${quantity} on the study surfaces, ${empty ? "empty site" : `with the ${stand.toLowerCase()} in place`}.`,
    caseColumn: "Scenario",
    casesTable: (quantity: string) => `${quantity} on the study surfaces, by scenario.`,
    emptySite: "Empty site",
    mean: "Mean",
    largeLoss: "Loses over 20\u00a0%",
    reduction: "Reduction compared with the empty site",
    withoutOwnShade: "Without self-shading",
    selfShading: "Reduction due to self-shading",
    atTarget: "At or above the target",
    // View studies: their scenarios include the site without neighbors, and views from the building have no comparison
    unsuitableSurfaces: { standing: (slope: string) => `Surfaces steeper than ${slope}°, unsuitable for a standing person`,
                          surface: (slope: string) => `Surfaces within ${slope}° of horizontal, unsuitable for a facade or window` } as Record<string, (slope: string) => string>,
    groundUnderBuildings: "Ground under buildings",
    ownFaces: (stand: string) => `Roofs and facades of ${stand}`,
    viewFrom: "View from",
    viewPicture: (quantity: string, stand: string, viewpoint: string) => `${quantity}, from ${stand} (${viewpoint}).`,
    viewCasesTable: (quantity: string, viewpoint: string) => `${quantity}, by scenario (${viewpoint}).`,
    belowHorizon: "Below the horizon",
    belowHorizonOpen: "Treated as open, because the project has no terrain",
    rules: "Rules and tolerances",
    rulesPlace: (heading: string) => `See ${heading}`,
    calculationColumns: ["Setting", "Value", "Studies"],
    calculationTable: "Rules and tolerances of the view studies, by study number.",
    viewReduction: "Reduction",
    viewReductionNote: {
      both: "The reduction of the empty site is relative to the site without neighbors. The reduction of the other scenarios is relative to the empty site.",
      neighbors: "The reduction of the empty site is relative to the site without neighbors.",
      building: "The reduction of each scenario is relative to the empty site.",
    },
    viewFeaturesTable: (quantity: string) => `${quantity}, by distant feature.`,
    facesOf: (stand: string) => `Facades and roofs of ${stand} by orientation`,
    surfacesByOrientation: "Study surfaces by orientation",
    meanOf: (quantity: string) => `Mean ${quantity.toLowerCase()}`,
    octagonCaption: (quantity: string) => `${quantity}, by surface orientation. The center shows surfaces facing up (roofs, ground).`,
    octagonCompass: ["N", "NE", "E", "SE", "S", "SW", "W", "NW"],
    orientation: "Orientation",
    surfaceShare: "Percentage of area",
    orientationTable: (quantity: string) => `${quantity}, by surface orientation.`,
    orientationNames: { up: "Facing up", N: "North", NE: "North-east", E: "East", SE: "South-east", S: "South", SW: "South-west", W: "West", NW: "North-west", down: "Facing down" } as Record<string, string>,
    months: ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"],
  },


  // Inspect: the Geometries panel over the 3D view, a file's summary, flipping its surfaces. The
  // titles of the roles are the layers' (layerNames).
  inspectFilesTitle: "Geometry",
  inspectViewOriginLabel: "View origin",
  inspectArrows: "Face normals",
  inspectFileLine: (triangles: number, areaSquareMetres: number) =>
    `${groupedDigits(triangles)} triangles, ${withUnit(formattedNumber(areaSquareMetres), "m²")}`,
  surfacesTurnedNotSaved: (count: number) =>
    (count === 1 ? "1 surface flipped, not saved" : `${groupedDigits(count)} surfaces flipped, not saved`),
  // The coordinates come formatted (formattedNumber): x, y and z, each from its minimum to its maximum.
  inspectBounds: (xMin: string, xMax: string, yMin: string, yMax: string, zMin: string, zMax: string) =>
    `Bounds: x ${xMin} to ${xMax}, y ${yMin} to ${yMax}, z ${zMin} to ${withUnit(zMax, "m")}`,
  georeferencedCoordinates: (kilometres: number) => `Georeferenced, about ${withUnit(groupedDigits(Math.round(kilometres)), "km")} from the origin.`,
  // The prompt under the test surfaces box after the project's first test surface file is imported (InspectPrompt)
  inspectPromptText: (fileName: string) =>
    `Check the orientation of the surfaces in ${fileName} before you run the analysis. Surfaces that face the wrong way are not protected.`,
  inspectPromptOpen: "Check geometry",
  // The way into the check of the geometry, pinned under Inputs' sections, and the way back, at the top of the Geometries panel
  checkGeometry: "Check geometry",
  backToInputs: "Back to inputs",
  inspectPromptNotNow: "Not now",
  inspectReadingFiles: "Reading the files…",       // until the first reply: a large context file takes seconds
  inspectSurfaces: (count: number) => `Surfaces: ${groupedDigits(count)}`,
  // The surfaces a run leaves out before sampling, in the words of skippedSurfaceReasons
  inspectNotFlat: (count: number, total: number) =>
    `${groupedDigits(count)} of ${groupedDigits(total)} surfaces ${count === 1 ? "is not flat and will be skipped." : "are not flat and will be skipped."}`,
  inspectNoArea: (count: number, total: number) =>
    `${groupedDigits(count)} of ${groupedDigits(total)} surfaces ${count === 1 ? "has no area and will be skipped." : "have no area and will be skipped."}`,
  inspectOverlapping: (count: number, total: number) =>
    `${groupedDigits(count)} of ${groupedDigits(total)} surfaces ${count === 1 ? "has overlapping triangles and will be skipped." : "have overlapping triangles and will be skipped."}`,
  // The check for test surfaces facing into the context, run only when the button is pressed
  inspectFindFacing: "Find surfaces facing into the context",
  inspectCheckingFacing: "Checking…",
  inspectFacing: (count: number, total: number) =>
    `${groupedDigits(count)} of ${groupedDigits(total)} surfaces ${count === 1 ? "faces" : "face"} into the context. `
    + (count === 1 ? "It is always shaded, so it has no effect." : "They are always shaded, so they have no effect."),
  inspectNoFacing: "No surface faces into the context.",
  inspectNothingToFaceInto: "There is no context to face into.",
  inspectFacingStaged: (count: number) =>
    `Flipped ${groupedDigits(count)} ${count === 1 ? "surface" : "surfaces"} that faced into the context. Not saved yet.`,
  inspectStageFacing: "Flip these",
  inspectViewOrigin: (x: string, y: string, z: string) => `The view is centered on x ${x}, y ${y}, z ${z} in the files' coordinates.`,
  flipMode: "Flip mode",
  flipAll: "Flip all",
  saveTurns: "Save",
  discardTurns: "Discard",
  restoreOriginal: "Restore original",
  closedAsWhole: "This file is a closed mesh, so its surfaces cannot be flipped.",
  // A set made in the app is built again from its picks or outline, so a flip of its file would not last
  pickedNotFlippable: "Picked faces point toward the side you clicked. To reverse a face, pick it again from the other side.",
  drawnNotFlippable: "Surfaces drawn on the ground always face up.",
  stagedTurnsDropped: "The file changed, so its unsaved flips were discarded.",
  saveTurnsBeforeLeaving: "Save the flipped surfaces before leaving the check?",
  stayInInspect: "Stay",
  inspectSaveUnderWay: "A save is under way.",
  inspectRestoreUnderWay: "A restore is under way.",
  // A save or restore changed a test surface file that an analysis read.
  analysisOutOfDateAfterSave: (criteria: number) => (criteria === 1
    ? "The surfaces changed, so 1 criterion is out of date. Run the analysis again in Envelope."
    : `The surfaces changed, so ${groupedDigits(criteria)} criteria are out of date. Run the analysis again in Envelope.`),
  goToEnvelope: "Go to Envelope",
  newProject: "New project",
  projectNameLabel: "Project name",
  projectNameHint: "Up to 64 letters, numbers, spaces, hyphens, underscores or brackets. Start with a letter or number.",
  createProject: "Create project",
  noProjectsYet: "No projects yet. Start a new one, or open an example.",
  showAllProjects: (count: number) => `Show all ${count}`,
  showFewerProjects: "Show fewer",
  examplesHeading: "Examples",
  exampleNeedsWeatherFile: "Needs an EPW weather file",

  // The projects folder and the menu of a project. The service's own reasons for a refusal are shown as it gives them.
  projectsFolderIs: "Projects folder: ",
  changeFolder: "Change folder",
  // Followed by projectNameInvalid
  foldersNotListed: (count: number, quotedNames: string) => (count === 1
    ? `The project folder ${quotedNames} is not shown because of its name. Rename the folder to see it here. `
    : `These project folders are not shown because of their names: ${quotedNames}. Rename them to see them here. `),
  folderPickerOpen: "Choose a folder in the window that opened on this computer. It may be behind the browser.",
  folderPickerUnavailableWay: [" To use another folder, start USC with ", { code: "usc ui --projects-folder <folder>" }, "."] as MessagePart[],
  projectsStayInFolder: (count: number, folder: string) => (count === 1 ? `Your project is still in ${folder}.` : `Your ${count} projects are still in ${folder}.`),
  moveProjectsHere: "Move them here",
  moveProjectHere: "Move it here",
  moveProjectsTitle: (count: number) => (count === 1 ? "Move your project too?" : "Move your projects too?"),
  moveProjectsExplanation: (count: number) => `${count === 1 ? "Your project is" : `Your ${count} projects are`} still in the earlier folder.`,
  moveFrom: "From",
  moveTo: "To",
  moveProjectsCare: "Moving to another disk can take a while. A project whose name is already in the new folder stays where it is.",
  moveProjectsButton: (count: number) => (count === 1 ? "Move project" : `Move ${count} projects`),
  movingProjects: "Moving the projects…",
  leaveProjects: "Leave them there",
  leaveProject: "Leave it there",
  projectsMoved: (count: number) => (count === 0 ? "No project was moved." : count === 1 ? "1 project moved." : `${count} projects moved.`),
  projectMoveProblem: (name: string, reason: string) => `${name}: ${reason}`,
  folderChangesOnceRunEnds: "The projects folder can be changed once the run has ended.",
  projectMenuOf: (projectName: string) => `Actions for ${projectName}`,
  projectMenuSymbol: "⋯",      // the menu button beside a project of the start screen
  projectMenuCaret: "▾",       // after the project name in the top bar
  openProjectFolder: "Open folder",
  renameProject: "Rename",
  deleteProject: "Delete",
  resetProjectToExample: "Reset to the example",
  projectChangesWaitForRun: "A run of this project is in progress. Rename, delete and reset wait until it has ended.",
  cancel: "Cancel",
  openFolderFailedTitle: "The folder could not be opened",
  renameProjectTitle: (projectName: string) => `Rename ${projectName}`,
  newProjectNameLabel: "New name",
  projectNameInvalid: "Use up to 64 letters, numbers, spaces, hyphens, underscores or brackets, starting with a letter or number.",
  projectNameIsWindowsDeviceName: (projectName: string) => `Windows does not allow '${projectName}' as a folder name. Choose another name.`,
  deleteProjectTitle: (projectName: string) => `Delete ${projectName}`,
  deleteProjectExplanation: (projectName: string) =>
    `The project ${projectName} and everything in its folder go to the recycle bin or trash, where you can restore them.`,
  projectFolderIs: "Folder: ",
  typeProjectNameToConfirm: (projectName: string) => `Type ${projectName} to confirm`,
  deleteProjectButton: "Delete project",
  resetProjectTitle: (projectName: string) => `Reset ${projectName} to the example`,
  resetProjectExplanation: (projectName: string, exampleTitle: string) =>
    `The inputs, settings and results of ${projectName} are replaced with a fresh copy of the example ${exampleTitle}. ` +
    "The current ones go to the recycle bin or trash. The project keeps its name.",
  resetProjectButton: "Reset project",
  settingsNotSavedSoNotRenamed: "The last change to the settings was not saved, so the project was not renamed. Save the settings again, then rename it.",
  requestDidNotReachEngine: "The request did not reach the USC engine. Check that it is still running, then try again.",
  requestRefusedWithoutReason: (status: number) => `The USC engine refused the request and gave no reason (status ${status}). Try again.`,

  // The sections of the Inputs workspace
  inputsSectionTitles: { location: "Location", site: "Site", base_image: "Base image", distant_features: "Distant features" },
  // Base image and Distant features in Inputs: what the project has, shown in the section that edits it
  baseImageNone: "No base image",
  distantFeaturesNone: "No distant features yet",
  distantFeaturesHelp: "Features too distant to model, such as the sea or a mountain. Draw them on the band around the site to use them in Views criteria and view studies.",
  featureCount: (count: number) => `${groupedDigits(count)} ${count === 1 ? "feature" : "features"}`,
  // The steps and their summary lines
  stepTitles: {
    criteria: "Criteria",
    envelope_and_massing: "Result",
  },
  // The site's files (the test surfaces belong to the criteria, the weather file to Settings): "1 volume, 2 surroundings files, terrain".
  inputsSummary: (volumeCount: number, contextCount = 0, hasTerrain = false, blockCount = 0) =>
    `${volumeCount} ${volumeCount === 1 ? "volume" : "volumes"}` +
    (contextCount > 0 ? `, ${contextCount} ${contextCount === 1 ? "context file" : "context files"}` : "") +
    (blockCount > 0 ? `, ${blockCount} ${blockCount === 1 ? "drawn block" : "drawn blocks"}` : "") +
    (hasTerrain ? ", terrain" : ""),
  maxVolumeMissing: "Maximum volume missing",
  // The site's location in Inputs' Location row: coordinates (a weather file with no place gives them too), the file's place, or none
  locationSummaryCoordinates: (latitudeText: string, northern: boolean, longitudeText: string, eastern: boolean) =>
    `${latitudeText}° ${northern ? "N" : "S"}, ${longitudeText}° ${eastern ? "E" : "W"}`,
  locationSummaryFromWeatherFile: (placeOrCoordinates: string) => `${placeOrCoordinates} (weather file)`,
  // A typed location within 25 km of a listed city is named after it: "Athens, Greece · 37.98° N, 23.73° E"
  locationNamedAfterCity: (city: string, country: string, coordinates: string) => `${city}, ${country} · ${coordinates}`,
  locationNotSet: "Location not set",
  // The project settings window (the settings every criterion shares), opened from the Project settings button in the top bar; named
  // apart from the Settings section of a criterion
  projectSettingsButton: "Project settings",
  // Where a setting to fix is, in "Fix the voxel size in Project settings to run the analysis"
  projectSettingsPlace: "Project settings",
  projectSettingsTitle: "Project settings",
  projectSettingsHint: (summaryText: string) => `${summaryText}. Opens the settings shared by all criteria.`,
  projectSettingsButtonWithFixes: (count: number) => `Project settings, ${count} ${count === 1 ? "setting" : "settings"} to fix`,
  closeProjectSettings: "Close",
  // The setup of a new project: the project settings a page at a time
  setupTitle: "Set up the project",
  setupPageOf: (page: number, pages: number) => `${page} of ${pages}`,
  setupLocationLine: "Enter the site's latitude and longitude, or add a weather file. Criteria based on the sun need one of the two. "
    + "Set North direction if north is not along the +Y axis of your model.",
  setupSiteTitle: "The site",
  setupSiteLine: "Choose how to define the largest volume that may be built. You can change this later in Inputs.",
  setupHeightsLine: "You can change them later in Project settings.",
  setupBack: "Back",
  setupNext: "Next",
  // Next on the site's page before a way in is chosen (a tile chooses, Next goes on)
  setupChooseWayFirst: "Choose how you define the site first",
  // Under the location while it is empty: going on is allowed
  setupNoLocationYet: "No location yet. You can add it later. Criteria and studies based on the sun need a location or a weather file.",
  setupStart: "Start",
  skipSetup: "Skip setup",
  openProjectSettings: "Open settings",
  // A setting that needs the surroundings or the terrain, shown greyed out in the window without them
  needsSurroundingsOrTerrain: "Add context or terrain in Inputs to use this.",
  siteMissing: "Site missing",
  // A project that uses its sites: "2 sites, 3,450 m², terrain"
  sitesInputsSummary: (siteCount: number, area: number, contextCount = 0, hasTerrain = false, blockCount = 0) =>
    `${siteCount} ${siteCount === 1 ? "site" : "sites"}, ${groupedDigits(Math.round(area))}\u00a0m²` +
    (contextCount > 0 ? `, ${contextCount} ${contextCount === 1 ? "context file" : "context files"}` : "") +
    (blockCount > 0 ? `, ${blockCount} ${blockCount === 1 ? "drawn block" : "drawn blocks"}` : "") +
    (hasTerrain ? ", terrain" : ""),
  addSiteToRun: "Draw a site to run the analysis",
  // Criteria with one criterion: its mode and its carving, "Solar heating, 56 % kept"
  criterionSummary: (modeName: string, carvingText: string) => `${modeName}, ${carvingText}`,
  // The analysis period in words, in the step summary and in the period's tooltip: "21 Dec, 10 to 14 h", "21 to 22 Dec,
  // 22 to 2 h" (one month written once), "1 Oct to 30 Apr, 0 to 23 h", "22 Dec to 21 Dec, 10 to 14 h" (across the new year within
  // one month). One date with hours across midnight is what the engine runs: every night of the year.
  periodSummary: (startMonth: number, startDay: number, startHour: number, endMonth: number, endDay: number, endHour: number) => {
    const hours = `${startHour} to ${endHour}\u00a0h`;
    const oneDate = startMonth === endMonth && startDay === endDay;
    if (oneDate && startHour > endHour) return `Every day, ${hours}`;
    return `${periodDatesInWords(startMonth, startDay, endMonth, endDay)}, ${hours}`;
  },
  voxelsOfSize: (voxelSizeText: string) => `${voxelSizeText} voxels`,
  keptShare: (percentText: string) => `keeps ${percentText} of the volume`,
  notRunYet: "Not run yet",
  outOfDateSummary: "Out of date",
  // A criterion's card: the result line of one that is current, else its status
  // The share of the volume that reached the criterion it kept (the maximum volume for the first, what the one before kept for a
  // later one) and, in a weighted mode, the performance: what reaches the test surfaces, as a share of what an empty site gives them
  criterionVolumeKept: (percentText: string, first: boolean) => `Keeps ${percentText} of the ${first ? "" : "remaining "}volume`,
  criterionVolumeKeptWithPerformance: (performanceText: string, keptText: string, first: boolean) =>
    `Performance ${performanceText}, keeps ${keptText} of the ${first ? "" : "remaining "}volume`,
  // A view criterion's line: what it kept of the view ("View kept 80 %", "Whole view kept"), then the volume as the other cards give it
  criterionVolumeKeptAfter: (resultText: string, keptText: string, first: boolean) => `${resultText}, keeps ${keptText} of the ${first ? "" : "remaining "}volume`,
  // Under the cards: the share of the maximum volume the criteria kept together and, with a base height,
  // the volume of it above the base height. "Result" with one criterion, "Combined result" with more.
  chainKept: (percentText: string, aboveBaseText: string | null, criteriaOn: number) =>
    `${criteriaOn > 1 ? "Combined result" : "Result"}: kept ${percentText} of the maximum volume`
    + (aboveBaseText === null ? "" : `, ${aboveBaseText} m³ of it above the base height`),
  criterionOutOfDate: "Out of date",
  criterionUpdatesFrom: (criterionName: string) => `Updates after ${criterionName}`,
  criterionRunning: "Running",
  criterionOff: "Off",
  allCriteriaOff: "All off",
  criterionNeedsTestSurfaces: "Choose test surfaces",
  criterionNotRunYet: "Not run yet",
  // Criteria with several criteria: the ones that are on in order, each with the share it kept, "Daylight on windows 70 %, then
  // Solar heating 80 %"
  criterionKeptInChain: (criterionName: string, percentText: string) => `${criterionName} ${percentText}`,
  criteriaThen: (earlierText: string, laterText: string) => `${earlierText}, then ${laterText}`,
  // The cards of the criteria, their menu and dialogs
  criteriaListLabel: "Criteria in carving order",
  addCriterion: "Add criterion",
  // The editor of one criterion (its header): back to the list, where it stands in carving order, its neighbours
  allCriteria: "All criteria",
  criterionPosition: (position: number, count: number) => `${position} of ${count}`,
  // Said by the editor's header after Previous or Next criterion: the criterion now shown and where it stands ("Daylight, 2 of 3")
  criterionShownAt: (name: string, position: string) => `${name}, ${position}`,
  previousCriterion: "Previous criterion",
  nextCriterion: "Next criterion",
  newCriterionModeTitle: "Choose a mode",
  addingCriterion: "Adding the criterion",
  // The panel of a card just selected, until its settings are in
  loadingCriterion: (criterionName: string) => `Loading the settings of ${criterionName}`,
  // A run refused because a criterion that is on protects nothing: said in that criterion's panel
  addTestSurfacesTo: (criterionName: string) => `Choose test surfaces for ${criterionName}.`,
  // A run's stage of one criterion, with several criteria: "Daylight on windows: Carving"
  criterionStage: (criterionName: string, stageName: string) => `${criterionName}: ${stageName}`,
  moveCriterion: (criterionName: string) => `Move ${criterionName}`,
  moveCriterionHint: "Drag to reorder, or press the up and down arrow keys",
  criterionSwitchLabel: (criterionName: string) => `Use ${criterionName}`,
  criterionMenuOf: (criterionName: string) => `Actions for ${criterionName}`,
  renameCriterion: "Rename",
  duplicateCriterion: "Duplicate",
  deleteCriterion: "Delete",
  onlyCriterionStays: "A project needs at least one criterion.",
  renameCriterionTitle: (criterionName: string) => `Rename ${criterionName}`,
  newCriterionNameLabel: "New name",
  criterionNeedsName: "A criterion needs a name.",      // the service's words for an empty name
  deleteCriterionTitle: "Delete criterion",
  deleteCriterionExplanation: (criterionName: string) =>
    `Delete ${criterionName} with its settings and results? Test surface files that no other criterion uses go to the recycle bin.`,
  notBuiltYet: "Not built yet",
  // What exists of the two parts of Envelope and massing: "Envelope built, massing not built".
  envelopePartStates: { current: "Envelope built", out_of_date: "Envelope out of date", missing: "Envelope not built" },
  carvingNeedsAnalysis: "Run the analysis to see the carving",
  envelopeNeedsAnalysis: "Run the analysis in Criteria before building the envelope",
  exportNeedsBuild: "Build the envelope to export it",

  // Inputs
  maxVolumeTitle: "Maximum volume",
  testSurfacesTitle: "Test surfaces",
  contextTitle: "Context",
  terrainTitle: "Terrain",
  weatherFileTitle: "Weather file",
  // The muted line under the title of a box
  optionalInput: "Optional",
  weatherAlsoInInputs: "Also in Inputs",
  maxVolumeHint: "The largest volume a building may occupy, as one or more closed meshes.",
  testSurfacesHint: "Surfaces that should keep their sun, daylight or views, such as the facades of neighboring buildings.",
  contextHint: "Existing buildings and trees around the site.",
  terrainHint: "The ground surface. It blocks sun and sky. Building is possible only above it.",
  weatherNeededFor: (modeNames: string) => `Needed for ${modeNames}.`,
  // The Location group of Settings
  useWeatherFileLocation: "Use the weather file's location",
  timeZoneEstimated: "estimated from the longitude, check it",
  timeZoneFromWeatherFileUnchecked: "from the weather file, check it for this longitude",
  timeZonesDiffer: (weatherFileZone: string, siteZone: string) => `The weather file uses ${weatherFileZone}, but the site's time zone is ${siteZone}.`,
  timeZoneFarFromLongitude: (siteZone: string) => `${siteZone} does not match this longitude. Check the time zone.`,
  locationPartlyTyped: "Enter the latitude, the longitude and the time zone.",
  // The city search and the world map of the Location group: a list of cities and an outline that come with the app, nothing online
  aboutMapData: "City list and world map from Natural Earth data (public domain).",
  findCity: "Find a city",
  findCityPlaceholder: "City name",
  citiesFound: "Cities found",
  cityResult: (name: string, otherName: string | null, country: string, utcOffset: string) =>
    `${name}${otherName === null ? "" : ` (${otherName})`}, ${country} · ${utcOffset}`,
  noCityFound: "No city of that name in the list. Pick the place on the map or enter its coordinates.",
  cityListLoading: "Reading the city list…",
  cityListFailed: "The city list could not be read. Enter the coordinates.",
  pickOnMap: "Pick on map",
  timeZoneFromNearestCity: (city: string, distanceKm: number) => `from ${city}, ${distanceKm} km away, check it`,
  timeZoneFromNearestCityUnnamed: "from the nearest listed city, check it",
  worldMapTitle: "Pick the location on the map",
  worldMapHelp: "Click the map to place the location. Scroll to zoom, drag to move the map.",
  worldMap: "World map. Arrow keys move it, + and − zoom, Enter places the location at the centre.",
  worldMapLoading: "Reading the map…",
  worldMapFailed: "The map could not be read. Enter the coordinates.",
  zoomIn: "Zoom in",
  zoomOut: "Zoom out",
  wholeWorld: "Whole world",
  closeWorldMap: "Close the map",
  noMapPointYet: "No location placed yet.",
  mapPointNearCity: (coordinates: string, distanceKm: number, city: string, country: string) =>
    `${coordinates} · ${distanceKm} km from ${city}, ${country}`,
  useThisLocation: "Use this location",
  orDropFilesHere: "You can also drag files onto this box.",
  orDropWeatherFileHere: "You can also drag the .epw file onto this box.",
  replaceFile: "Replace",
  removeFile: (fileName: string) => `Remove ${fileName}`,
  fileRemoved: (fileName: string) => `${fileName} was removed.`,
  undoRemoval: "Undo",
  removedFilesKept: (count: number) => (count === 1 ? "1 removed file is kept in the project folder." : `${count} removed files are kept in the project folder.`),
  showRemovedFiles: "Show",
  removeFileTitle: (fileName: string) => `Remove ${fileName} from the project. The file is kept in the project folder, under inputs/removed`,
  triangleCount: (count: number) => `${groupedDigits(count)} ${count === 1 ? "triangle" : "triangles"}`,
  fileProblem: (fileName: string, reason: string) => `${fileName}: ${reason}`,
  // A file the service accepted (the engine reads it) that the 3D view cannot draw, said in its box as fileProblem(name, reason)
  meshCannotBeDrawn: "The 3D view cannot show this file. The analysis still uses it.",
  meshTypeCannotBeShown: (extension: string) => `Meshes of type '${extension}' cannot be shown.`,
  // The Base image section of Inputs: the user's own map or plan under the model, and its numbers
  baseImageTitle: "Base image",
  baseImageHint: "A map or plan of the site as a PNG or JPEG, shown flat under the model to trace from.",
  baseImageAdd: "Add",
  baseImageReplace: "Replace",
  baseImageRemove: "Remove",
  baseImagePixelSize: (widthText: string, heightText: string) => `${widthText} × ${heightText} px`,
  baseImageCentreX: "Center X",
  baseImageCentreY: "Center Y",
  baseImageScale: "Scale",
  baseImageWidth: "Width",
  baseImageRotate: "Rotate",
  baseImageMatchTool: "Match two points",
  baseImageScaleTool: "Scale",
  baseImageRotateTool: "Rotate",
  baseImageMoveTool: "Move",
  baseImageReset: "Reset",
  baseImageResetTitle: "Center the image on the model, with its top facing north",
  baseImageUndo: "Undo",
  baseImageRedo: "Redo",
  baseImageRemoved: (fileName: string) => `Removed ${fileName}.`,
  baseImageCentreNotNumber: "The center must be a number.",
  baseImageScaleNotPositive: "The scale must be a number above zero.",
  baseImageWidthNotPositive: "The width must be a number above zero.",
  baseImageUseNorth: "Use the image's north",
  baseImageNorthQuestion: (newNorth: string, currentNorth: string) =>
    `North becomes ${newNorth}° (now ${currentNorth}°). Results that use north go out of date.`,
  baseImageChangeNorth: "Change north",
  baseImageRotateNotNumber: "The rotation must be a number.",
  baseImageCannotDecode: "The browser could not read this image. Save it again as PNG or JPEG and replace it.",
  // The bar of an alignment tool: what to click or type next, and why a click was not kept
  baseImagePrompts: {
    clickOnImage: "Click a point on the image",
    clickOnModel: "Click the same point on the model",
    clickSecondOnImage: "Click a second point on the image",
    clickSecondOnModel: "Click the same second point on the model",
    clickLineOnModel: "Click the two ends of the line on the model",
    typeLength: "Type the real length of the line, in m",
    typeBearing: "Type the line's bearing from north, in °",
    tooClose: "The two points are too close. Click a point farther away.",
    outsideImage: "Click on the image.",
    ready: "Press Apply",
  },
  // The bar of an alignment tool in the view (BaseImageAligner.tsx)
  baseImageApply: "Apply",
  baseImageCancel: "Cancel",
  baseImageRotateBy: "Rotate by",
  baseImageRotateByBearing: "Type a bearing",
  baseImageRotateByModelLine: "Click a model line",
  baseImageLength: "Length",
  baseImageBearing: "Bearing",
  // A site as the input: the choice between a maximum volume and a site, the Site card, drawing and editing
  inputChoiceTitle: "Start from",
  inputChoiceMaxVolume: "Maximum volume",
  inputChoiceMaxVolumeLine: "Add mesh files of the largest volume a building may take",
  inputChoiceSite: "Sites",
  inputChoiceSiteLine: "Draw the site boundaries in the view and give each a height",
  useSiteInstead: "Draw sites instead",
  useMaxVolumeInstead: "Use a maximum volume instead",
  switchInputTitle: (toSite: boolean) => (toSite ? "Draw sites instead?" : "Use a maximum volume instead?"),
  switchInputText: (toSite: boolean) => `The results will go out of date. Your ${toSite ? "maximum volume files are" : "sites are"} kept, so `
    + "you can switch back.",
  switchInput: "Switch",
  siteTitle: "Sites",
  siteHint: "Site boundaries, each with its maximum building height.",
  drawSite: "Draw",
  // Drawn context blocks
  drawBlock: "Draw",
  blockNamed: (number: number) => `Block ${number}`,
  blockNameLabel: "Block name",
  blockHeightLabel: (blockName: string) => `${blockName}: height`,
  editBlock: "Edit",
  placeBlockOnTerrain: "Place on terrain",
  removeBlockShort: "Remove",
  blockActions: (blockName: string) => `Actions for ${blockName}`,
  drawnBlocks: "Drawn blocks",
  blockHeightHeading: "Height (m)",      // one line over the height column of the drawn blocks
  undoBlockChange: "Undo",
  // Sites from DXF and OBJ files
  importSites: "Import",
  // Test surfaces picked on the surroundings, and surface sets
  pickFromSurroundings: "Pick",
  pickingSurfaces: "Picking test surfaces",
  pickingSteps: {
    context: "Click the facades and roofs of the context to protect. Click a picked face again to remove it.",
    max_volume: "Click the facades and roofs of the maximum volume to protect. Click a picked face again to remove it.",
  },
  pickOn: "Pick on",
  pickOnNames: { context: "Context", max_volume: "Maximum volume" },
  pickedSetTarget: "Add picked faces to",
  newSurfaceSet: "New set",
  addToSurfaceSet: (name: string) => `Add to ${name}`,
  surfaceSetName: "Name of the new set",
  editingSurfaceSet: (name: string) => `Editing ${name}`,
  useFaces: (count: number) => `Use ${count} ${count === 1 ? "face" : "faces"}`,
  savePicks: "Save picks",
  renameSurfaceSet: "Rename",
  renameSurfaceSetTitle: (name: string) => `Rename ${name}`,
  editPicks: "Edit picks",
  surfaceSetActions: (name: string) => `Actions for ${name}`,
  renameSurfaceSetNamed: (name: string) => `Rename ${name}`,
  editPicksNamed: (name: string) => `Edit picks of ${name}`,
  editGroundOutlineNamed: (name: string) => `Edit outline of ${name}`,
  pickedOnSurroundings: "picked in the view",
  drawnOnGround: "drawn on the ground",
  drawGroundSurface: "Draw",
  editGroundOutline: "Edit outline",
  surfaceSetsHint: "Windows, facades or roofs that should keep their sun, daylight or views. Import files, or pick faces on the context or on the maximum volume.",
  usedBy: (names: string) => `Used by ${names}`,
  surfaceSetInUse: (names: string) => `Used by ${names}. Turn it off there before you remove it.`,
  noSurfaceSets: "The project has no test surfaces yet. Import files or pick them in Inputs.",
  openInputs: "Open Inputs",
  useSurfaceSet: (name: string) => `Use ${name}`,
  picksLost: (count: number) => `${count} picked ${count === 1 ? "face is" : "faces are"} no longer there`,
  importSitesTitle: (fileName: string) => `Import sites from ${fileName}`,
  importSitesFound: (count: number, unit: string) =>
    `${count} closed ${count === 1 ? "polyline" : "polylines"}, read in ${unit}. The height differences between them are kept, starting from the base level of new sites.`,
  importSiteLine: (areaText: string, riseText: string, holeCount = 0) =>
    `${areaText}\u00a0m², rise ${riseText}\u00a0m${holeCount > 0 ? `, ${holeCount} ${holeCount === 1 ? "hole" : "holes"}` : ""}`,
  importLeftOut: "Not imported:",
  importFarFromInputs: (kilometres: string) => `The outlines are ${kilometres}\u00a0km from the other inputs. Are they in the same coordinates?`,
  importSitesButton: (count: number) => `Import ${count} ${count === 1 ? "site" : "sites"}`,
  placeOnTerrain: "Place on terrain",
  placeOnTerrainHint: "Moves each vertex to the height of the terrain.",
  placeOnTerrainNeedsTerrain: "Add terrain in Inputs to use this",
  placedOffTerrain: (count: number) => `${count} ${count === 1 ? "vertex has" : "vertices have"} no terrain under ${count === 1 ? "it" : "them"} and kept ${count === 1 ? "its" : "their"} elevation.`,
  siteDropHint: "You can also drag a DXF or OBJ file of closed polylines onto this box.",
  siteEmptyHint: "Draw the site boundary in the 3D view, then click its vertices to set their elevations.",
  siteName: (number: number) => `Site ${number}`,
  siteHeightOf: (siteName: string) => `Max height of ${siteName}`,
  siteBaseOf: (siteName: string) => `Base height of ${siteName}`,
  siteNoBase: "none",
  doubleClickToRename: "Double-click to rename",
  siteBaseNotBelowMax: (base: number, top: number) =>
    `its base height (${formattedNumber(base)} m) must be less than its max height (${formattedNumber(top)} m)`,
  heightsGroup: "Heights",
  baseHeight: "Base height",
  maxHeight: "Max height",
  forAllSites: "All sites",
  perSite: "Per site",
  baseHeightHelp: (fromSites: boolean) => "The volume below the base height is never carved. Set it to the height of an existing or permitted building to find how much more can be built above it. "
    + (fromSites ? "Measured from each site's lowest corner." : "Measured from the lowest point of the maximum volume."),
  maxHeightHelp: "Maximum building height, measured from the lowest corner of each site.",
  maxHeightOnlyForSites: "Only for sites. The imported maximum volume sets its own height.",
  heightNeedsValue: "Enter the max height for all sites.",
  heightNotPositive: "A height must be more than 0 m.",
  siteNameOf: (siteName: string) => `Name of ${siteName}`,
  siteArea: (area: number) => `${groupedDigits(Math.round(area))}\u00a0m²`,
  // A site's area and its holes: "2 697 m², 1 hole"
  siteAreaAndHoles: (area: number, holeCount: number) =>
    `${groupedDigits(Math.round(area))}\u00a0m²${holeCount > 0 ? `, ${holeCount} ${holeCount === 1 ? "hole" : "holes"}` : ""}`,
  holeName: (number: number) => `Hole ${number}`,
  holeActions: (siteName: string, number: number) => `Actions for hole ${number} of ${siteName}`,
  makeHoleOf: (siteName: string) => `Make it a hole in ${siteName}`,
  deleteHole: "Delete hole",
  holeVertexHandle: (hole: number, index: number) => `Hole ${hole} vertex ${index}`,
  sitesOverlap: (first: string, second: string) => `${first} and ${second} overlap. Check their outlines.`,
  siteLiesInside: (inner: string, outer: string) => `${inner} lies inside ${outer}. Make it a hole of ${outer}, or move it.`,
  siteOverlapsAnother: "This site overlaps another site",
  holeTooFewVertices: (number: number) => `hole ${number} needs at least 3 vertices`,
  holeCrossesItself: (number: number) => `hole ${number} crosses itself`,
  holeTooSmall: (number: number, area: number) => `hole ${number}'s area is ${area.toFixed(2)}\u00a0m², less than 1\u00a0m²`,
  holeNotInside: (number: number) => `hole ${number} is not strictly inside the outline`,
  holesTouch: (first: number, second: number) => `hole ${first} and hole ${second} touch or cross`,
  siteElevations: (rise: number) => (rise < 0.005 ? "Flat" : `Elevations 0 to ${formattedNumber(rise)}\u00a0m`),
  siteActions: (siteName: string) => `Actions for ${siteName}`,
  renameSite: "Rename",
  editSite: "Edit outline",
  deleteSite: "Delete",
  sitesSummary: (count: number, area: number) => `${count} ${count === 1 ? "site" : "sites"}, ${groupedDigits(Math.round(area))}\u00a0m²`,
  siteNoNumber: "a vertex is missing a coordinate",
  siteTooFewVertices: "an outline needs at least 3 vertices",
  siteCrossesItself: "the outline crosses itself",
  siteTooSmall: (area: number) => `the site's area is ${area.toFixed(2)}\u00a0m², less than 1\u00a0m²`,
  siteHeightNotPositive: "the height must be more than 0\u00a0m",
  siteTooLow: (rise: number) => `this site rises ${rise.toFixed(2)}\u00a0m, so its height must be more than ${rise.toFixed(2)}\u00a0m`,
  siteNotSaved: (reason: string) => `Not saved: ${reason}.`,
  drawingSite: (siteName: string) => `Drawing ${siteName}`,
  drawingHole: (siteName: string) => `Drawing a hole in ${siteName}`,
  drawHole: "Draw hole",
  drawingSteps: "Click to add points · click the first point or press Enter to close · Backspace removes the last · Esc cancels",
  rectangleSteps: "Click one corner, then the opposite corner · Backspace removes the corner · Esc cancels",
  tiltedRectangleSteps: "Click two points for the first side, then a third for the width · Shift holds the side to 15° steps · "
    + "Backspace removes the last point · Esc cancels",
  drawShapes: "Shape",
  shapePolygon: "Polygon",
  shapeRectangle: "Rectangle",
  shapeTiltedRectangle: "Tilted rectangle",
  rectangleSize: (length: number, width: number) => `${formattedNumber(length)} × ${formattedNumber(width)} m`,
  editingSite: (siteName: string) => `Editing ${siteName}`,
  moveOutlineHandle: "Move the whole outline",
  editingSteps: "Drag the square in the middle to move the whole outline · drag a vertex to move it · click it to type its elevation · double-click an edge to add a vertex · Delete removes the "
    + "selected vertex",
  doneDrawing: "Done",
  cancelDrawing: "Cancel",
  undoSiteChange: "Undo",
  redoSiteChange: "Redo",
  segmentLength: (length: number) => `${formattedNumber(length)}\u00a0m`,
  vertexElevation: "Elevation",
  vertexElevationHelp: "In the coordinates of the input files",
  relativeElevation: (value: number) => `${value >= 0 ? "+" : ""}${formattedNumber(value)}\u00a0m above the lowest point`,
  vertexHandle: (index: number) => `Vertex ${index}`,
  siteCannotBeDrawnWhileRunning: "Sites cannot change while the analysis runs.",
  inputsSizeTitle: "Overall size",
  inputsSize: (sideX: string, sideY: string, sideZ: string) => `${sideX} × ${sideY} × ${sideZ}\u00a0m`,

  // Mode. The names, lines and tooltips of the modes are in mode_tiles.json.
  modeGroupLabel: "Mode",
  firstModeTitle: "Choose a mode for the first criterion",
  chooseModeSummary: "Choose a mode",
  criterionModeLine: (plainName: string) => `Mode: ${plainName}`,
  // After a mode change that set values the user had set back to the new mode's own (the new mode refuses them).
  valuesResetForMode: (listedLabels: string, count: number, modeName: string) => (count === 1
    ? `${listedLabels} was reset to its default, because ${modeName} cannot use the previous value.`
    : `${listedLabels} were reset to their defaults, because ${modeName} cannot use the previous values.`),
  engineName: (engineName: string): MessagePart[] => ["Engine name: ", { code: String(engineName) }],
  // A tile's description for a screen reader: the text of its tooltip after the name, which the tile itself says.
  modeTileDescription: (oneLine: string, description: string, needs: string, engineName: string) =>
    `${oneLine}. ${description} ${needs} Engine name: ${engineName}`,
  // Under the tiles while Night cooling is the chosen mode (the tile itself shows the symbol and the name only).
  modeIsExperimental: (plainName: string, limit: string | undefined) => `${plainName} is experimental${limit === undefined ? "" : ` and ${limit}`}.`,
  limitOfExperimentalMode: { radiative_cooling: "assumes horizontal test surfaces" } as Partial<Record<string, string>>,

  // Run buttons. The reasons a run button waits, and those a carving change or a build waits for, fill the same slots:
  // a reason of one sentence has no final period, one of two sentences ends each with one.
  runAnalysis: "Run analysis",
  runInProgress: "A run is in progress",
  addMaxVolumeToRun: "Add a maximum volume to run the analysis",
  addTestSurfacesToRun: "Choose test surfaces to run the analysis",
  addMaxVolumeAndTestSurfacesToRun: "Add a maximum volume and choose test surfaces to run the analysis",
  // The same with sites as the way in, where there is no maximum volume file to add
  addSiteAndTestSurfacesToRun: "Draw a site and choose test surfaces to run the analysis",
  // Another criterion that is on protects nothing (the run refuses to start until every one protects something)
  addTestSurfacesOfCriterionToRun: (criterionName: string) => `Choose test surfaces for ${criterionName} to run the analysis`,
  openCriterion: (criterionName: string) => `Open ${criterionName}`,
  // Every criterion is off (the service's words for the refusal)
  turnOnCriterionToRun: "Turn on a criterion to run",
  fixSettingsToRun: "Fix the settings above to run the analysis",
  // The shown criterion's messages that name no setting, with several criteria
  fixSettingsOfCriterionToRun: (criterionName: string) => `Fix the settings of ${criterionName} to run the analysis`,
  fixSettingsInStepToRun: (stepTitle: string) => `Fix the settings in ${stepTitle} to run the analysis`,

  // Warm-up and device status
  gpuPreparing: "Preparing the GPU",
  gpuWarmUpHint: "You can open a project and add files now. The run buttons wait until the GPU is ready.",
  gpuReady: "GPU ready",
  gpuReadyWithDevice: (deviceName: string) => `GPU ready: ${deviceName}`,
  // Beside the device status, after a run of the open project in this page: how long the last one took.
  lastRun: (secondsText: string) => `Last run ${secondsText}`,
  cpuMode: "CPU mode",
  gpuNotAvailable: "GPU not available",
  noCudaGpuFound: "No CUDA-enabled GPU found. USC runs on the CPU, which is slower.",
  cpuModeChosenAtLaunch: "CPU mode, chosen at launch.",      // usc ui --device cpu on a computer that has a CUDA device
  runButtonWaitsForGpu: "Waiting for the GPU to be ready",

  // Empty, error and warning states
  // An empty project before a way in is chosen: either way starts it
  noInputsYet: "Draw a site or add a maximum volume to start",
  addFiles: "Import",
  orTryAnExample: "or try an example",
  weatherFileNeeded: "Add a weather file in Inputs to run this mode",
  // A criterion that is on has a mode that needs a weather file (with several criteria the shown one is named too)
  weatherFileNeededFor: (criterionName: string) => `Add a weather file in Inputs to run ${criterionName}`,
  // A criterion that is on reads only the sun's position (Sun hours): a typed location serves as well as a weather file
  locationNeeded: "Set the location in Inputs to run this mode",
  locationNeededFor: (criterionName: string) => `Set the location in Inputs to run ${criterionName}`,
  fixSettingToRun: (settingLabel: string) => `Fix the ${inSentence(settingLabel)} to run the analysis`,
  fixSettingInStepToRun: (settingLabel: string, stepTitle: string) => `Fix the ${inSentence(settingLabel)} in ${stepTitle} to run the analysis`,
  // A setting of the shown criterion, with several criteria
  fixSettingOfCriterionToRun: (settingLabel: string, criterionName: string) =>
    `Fix the ${inSentence(settingLabel)} of ${criterionName} to run the analysis`,
  settingsToFix: (count: number) => `${count} ${count === 1 ? "setting" : "settings"} to fix`,
  gridOverBudget: (voxelsPerSide: number, totalVoxels: number, budgetVoxels: number, smallestVoxelSize: number) => ({
    description: `This grid would have ${groupedDigits(voxelsPerSide)} voxels per side, ${groupedDigits(totalVoxels)} in total. ` +
      `The analysis can handle up to ${groupedDigits(budgetVoxels)}.`,
    advice: `Use ${smallestVoxelSize}\u00a0m or more.`,   // shown in bold
  }),
  details: "Details",
  resultsOutOfDate: "Results are out of date. Run the analysis again.",
  runCancelled: "Cancelled.",
  engineStopped: ["The USC engine stopped. Start it again with ", { code: "usc ui" }, ", then reload this page."] as MessagePart[],
  accessLost: ["This page is no longer connected to the app. Open the new link shown in the window where you started ", { code: "usc ui" }, "."] as MessagePart[],
  resultsUpToDate: "Results are up to date",
  settingsNotSaved: "The last change to the settings was not saved.",
  runOfProjectElsewhere: "A run of this project is in progress, perhaps in another tab.",
  saveAgainAfterThatRun: "Save again once it has ended.",
  saveAgainOrRun: "Save again, or start a run, which saves the settings first.",
  saveAgain: "Save again",
  modelMoreThan10Km: "This model is more than 10\u00a0km across. Is it in meters?",
  modelLessThan1M: "This model is less than 1\u00a0m across. Is it in meters?",

  // Units written after the numbers of the run steps
  units: { shadeHours: "m²·h", percent: "%", metres: "m", squareMetres: "m²", cubicMetres: "m³", seconds: "s", minutes: "min", hours: "h" },

  // Runs and their progress
  runProgress: "Run progress",
  // The stamp at the top of the 3D view while a dimmed result is shown.
  viewerStampOutOfDate: "Out of date",
  // By workspace mode: what brings the result up to date (Envelope's stamp has a button for it)
  viewerStampOutOfDateNotes: {
    design: "This result does not match the current settings.", develop: "This result does not match the current settings. Build the massing again.",
    simulate: "This result does not match the current settings. Run the study again.",
  } as Record<string, string>,
  viewerStampUpdating: "Updating",
  viewerStampUpdatingNote: "A new result is being calculated.",
  stageStates: { waiting: "waiting", running: "running", done: "done" },
  rayBatches: (done: number, total: number) => `${groupedDigits(done)} of ${groupedDigits(total)} batches`,
  // The carving's progress as a whole percent, rounded down so that it reads 100 % only when done. From the two counts, multiplied before
  // they are divided: 290 / 1000 * 100 is 28.999999999999996, which rounded down would read 28 %.
  carvingPercentDone: (done: number, total: number) => formatPercent(Math.floor((done * 100) / total)),
  elapsedTime: (secondsText: string) => `Elapsed ${secondsText}`,
  cancelRun: "Cancel",
  runFailed: "The run failed.",
  errorType: (errorType: string) => `Error type: ${errorType}`,
  goToSetting: (settingLabel: string) => `Go to ${inSentence(settingLabel)}`,
  // A run refused for the settings of a criterion other than the one shown (several criteria)
  runFailedForCriterion: (criterionName: string) => `The run failed because of an error in the settings of ${criterionName}.`,
  goToSettingOf: (settingLabel: string, criterionName: string) => `Go to ${inSentence(settingLabel)} of ${criterionName}`,
  runConnectionLost: "The connection to the engine was lost during the run.",
  runReportUnreadable: "Could not read the run report. Build the envelope or the massing again to write a new one.",
  warningsTitle: "Warnings",
  engineWarnings: "Engine messages",
  issueOfCriterion: (criterionName: string, text: string) => `${criterionName}: ${text}`,
  issueOfStudy: (studyName: string, text: string) => `${studyName}: ${text}`,
  // Two criteria in the summary that would read alike, numbered in chain order.
  numberedName: (name: string, number: number) => `${name} (${number})`,
  // A run's warnings by their code (common/issue_text.ts)
  issues: {
    everythingCarved: "The whole volume was removed. The cutoff is probably too low.",
    allDecidedCarved: "Only the parts that cannot be carved remain, such as the base volume. The cutoff is probably too low.",
    nothingCarved: "Nothing was removed. The cutoff is probably too high.",
    nothingScored: "Nothing was removed, because no voxel blocks what this criterion protects.",
    viewKeptEverythingCarved: "The whole volume had to be removed to keep this view. Lower the required view.",
    viewKeptAllDecidedCarved: "Only the parts that cannot be carved remain, such as the base volume. Lower the required view.",
    viewHeightEverythingCarved: (height: string) =>
      `The whole volume had to be removed to keep the whole view of the test points from ${height} m up. A greater height includes fewer test points and keeps more volume.`,
    viewHeightAllDecidedCarved: "Only the parts that cannot be carved remain, such as the base volume. A greater height includes fewer test points and keeps more volume.",
    // At 0 m every test point is included already: there is no lower height to suggest.
    viewHeightNothingCarved: (height: string) =>
      `Nothing was removed, because the volume does not block the view of the test points from ${height} m up.${Number(height) > 0 ? " Lower the height to include more test points." : ""}`,
    viewHeightNothingDecidedCarved: (height: string) =>
      `Nothing was removed. No part that can be carved blocks the view of the test points from ${height} m up.`,
    viewKeptNothingCarved: "Nothing was removed, because the volume already allows the required view.",
    nothingLeftToCarve: "The previous criterion removed the whole volume, so this criterion had no effect.",
    performanceEverythingCarved: "Everything this criterion can remove had to be removed to keep this performance. Lower the performance to keep.",
    performanceNotReached: (mostPercent: string, volumeNeverRemoved: boolean) =>
      `The required performance cannot be reached: a cut gives ${mostPercent}\u00a0% at most. The result removes the least that keeps this much.`
      + (volumeNeverRemoved ? " The volume under the base height is never removed." : ""),
    performanceNoOpenRays: "Nothing reaches the test surfaces of this criterion on an empty site, so there is no performance to keep.",
    thresholdValueDisagrees: "The settings give the carving rule two different values. The one written with the rule is used.",
    settingsUnused: (labels: string[]) => `This mode does not use: ${labels.join(", ")}.`,
    smoothingClipped: (radius: string) =>
      `Score smoothing was reduced to ${radius} m, the maximum for this voxel size.`,
    edgeTaperIgnored: "Lower weight near edges has no effect in this mode.",
    edgeTaperExcluded: "A test surface is narrower than about twice the distance set in Lower weight near edges, so it is only partly protected.",
    testPointsBlocked: (blocked: string, total: string) =>
      `${blocked} of ${total} test points have no view of the sky, because the context or the terrain covers them. They have no effect. Check the position and orientation of the test surfaces.`,
    testSurfacesSkipped: (counts: string) =>
      `Test surfaces that were skipped and are not protected: ${counts}. Each surface must be a single flat face without overlapping triangles. Turn on Skipped test surfaces in the Layers menu to see them.`,
    horizontalTestSurfaces: (flat: string, total: string) =>
      `${flat} of ${total} test points are on horizontal surfaces, where the angle rule protects only the sky directly above.`,
    contextNotClosed: "The context is not a closed mesh. Where it overlaps the maximum volume, the overlap may not be removed correctly. It still blocks sun, sky and views.",
    footprintUnreadable: "The footprint of the maximum volume could not be read. The massing uses the footprint of the voxels.",
    footprintMismatch: (percent: string) =>
      `The footprint of the maximum volume does not match the voxels (${percent}% of them lie outside it). The massing uses the footprint of the voxels.`,
    raisedPart: (height: string) => `A part of the envelope starts ${height} m above the lowest point. Its storeys are numbered from the lowest point.`,
    noPlatesFit: "No storey of the massing fits the envelope with these settings.",
    nonfiniteScores: (percent: string) => `${percent}% of the voxels have no valid score and are always removed. Check the input geometry.`,
    noSunVectors: "The sun is never above the “Ignore sun below” altitude in the analysis period, so nothing was removed.",
    noSunPositions: "The sun is never above the “Ignore sun below” altitude in the analysis period, so every test point has 0 sun hours.",
    studySurfacesWithoutPoints: (spacing: string, count: string) =>
      `The study surfaces have no test points at a spacing of ${spacing} m. Each surface must be a single flat face. The results are only for the ${count} test points on the faces of the building.`,
    noColdHours: "No hour in the analysis period is colder than the balance temperature, so the sun is never useful and nothing was removed. Extend the period or raise the balance temperature.",
    harmEverywhere: "In every part of the sky, the overheating is greater than the useful sun, so nothing was removed. Shorten the period or turn off Subtract summer overheating.",
    zeroWeights: "The sun has no benefit for the typical building in the analysis period, so nothing was removed. Extend the period.",
    noSunInPeriod: "The weather file has no sunlight in the hours that count, so nothing was removed. Change the analysis period.",
    dewPointOutsideFit: (celsius: string, lowest: string, highest: string) =>
      `The night dew point, ${celsius} °C, is outside the range of the sky emissivity formula (${lowest.replace("-", "−")} to ${highest} °C). The cooling weights may be inaccurate.`,
    balancePointUnused: "The balance temperature is not used, because the hours are weighted by the typical building.",
    rayBatchClamped: (size: string) => `Rays per batch was too large and was lowered to ${size}.`,
    keptLargestPart: "Every piece of the envelope is very small. Only the largest was exported, with any pieces of the base volume.",
    meshPartsRemoved: (parts: string, volume: string) =>
      `${parts} small ${parts === "1" ? "piece" : "pieces"} of the envelope, ${volume} m³ in total, ${parts === "1" ? "was" : "were"} left out of the exported mesh.`,
    cleanupRemovedEverything: "The exported envelope is empty, because every piece of it is smaller than the limit in Drop pieces smaller than. Lower the limit.",
    cleanupRemovedThinParts: "The exported envelope is empty, because only single voxels or pairs of voxels were left. Use a smaller voxel size.",
    runReportNotWritten: (oldReportStays: boolean) =>
      `The run report could not be written. The results are complete.${oldReportStays ? " The report shown is from an earlier run." : ""} Close the report if another program has it open, then run again.`,
    keptVolumeNotRecorded: "These results come from an older version of the program. The export may have lost small parts of the base volume. Run the carving again.",
    siteRulesWithoutASite: (names: string[]) => `There are rules for ${names.join(", ")}, but no site has this name. These rules have no effect.`,
    sitesWithOneName: (names: string[]) => `More than one site is named ${names.join(", ")}, so they all take the same rules. Give each site a name of its own.`,
    experimentalMode: "This mode is experimental and may change.",
    viewKeptDisagrees: "The settings give the required view two different values. The one written with the rule is used.",
    // What a view criterion looks at, inside the two sentences below
    theFeatures: "the features",
    theViewTargets: "the view targets",
    viewPointsBlocked: (blocked: string, total: string, lookedAt: string) =>
      `${blocked} of ${total} test points have no view, because they are inside the context or below the terrain, or because existing buildings or the terrain hide ${lookedAt}. Check the position and orientation of the test surfaces.`,
    viewPointsBlockedBuildingsDoNotHide: (blocked: string, total: string, lookedAt: string) =>
      `${blocked} of ${total} test points have no view, because they are below the terrain or the terrain hides ${lookedAt}. Check the position and orientation of the test surfaces.`,
    viewNoOpenRays: "No feature is visible from the test surfaces, so nothing was removed. Existing buildings may hide the features, and nothing below the horizon is visible from a surface facing up. Check the features, the test surfaces and View from.",
    viewNoOpenRaysToTargets: "No view target is visible from the test surfaces, so nothing was removed. Check which way the targets face and what stands between them and the test surfaces.",
    viewKeptNotReached: (reached: string) =>
      `The required view cannot be reached. The result keeps the maximum possible, ${reached} % of the view.`,
    viewBelowHorizonWithoutGround: (featureName: string) =>
      `Part of ${featureName} is below the horizon and the project has no terrain, so nearby ground may be counted as a view of ${featureName}. Add a terrain, or draw ${featureName} above the horizon only.`,
    viewBelowHorizonTerrainBlocksNothing: (featureName: string) =>
      `Part of ${featureName} is below the horizon and Account for context blocking is off, so nearby ground may be counted as a view of ${featureName}. Turn on Account for context blocking, or draw ${featureName} above the horizon only.`,
    viewCellsCoarsened: "The view directions are more than one voxel apart at the far side of the site, so the result may show bands. Use a larger voxel size or smaller features.",
    viewKeptUnused: (label: string) => `${label} is used only with the carving rule Share of the view.`,
    viewFromHeightUnused: (label: string) => `${label} is used only with the carving rule Whole view.`,
    scoreSmoothingUnused: (label: string) =>
      `${label} is used only with the carving rule Share of the view.`,
    viewNoSurfaceToStandOn: (slope: string) =>
      `Every test surface is steeper than ${slope}°, which is too steep for a standing person. No view is protected and nothing was removed. Choose Facade or window under View from.`,
    viewSurfacesTooSteep: (count: string, all: string, slope: string) =>
      `${count} of ${all} test points are on surfaces steeper than ${slope}°, which is too steep for a standing person. Their view is not protected.`,
    viewSurfacesSuitStanding: (count: string, all: string, slope: string) =>
      `${count} of ${all} test points are on surfaces within ${slope}° of horizontal, such as ground. Only directions above the surface are included there. For the view of a person, set View from to Standing person.`,
    viewHeightAbovePoints: (height: string, top: string) =>
      `Nothing was removed for the views. Only test points from ${height} m up are included, but the highest is ${top} m above the lowest. Lower the height.`,
    viewCountedPointsLoseView: (height: string, kept: string) =>
      `The test points from ${height} m up keep ${kept} % of their view. Parts that cannot be carved, such as the base volume, block the rest.`,
  },
  warningCount: (count: number) => `${count} ${count === 1 ? "warning" : "warnings"}`,
  summaryWithWarnings: (summary: string, warningsText: string) => `${summary}, ${warningsText}`,

  // Carving
  angleRuleHasNoThreshold: "The angle rule has no cutoff. Everything above the planes is removed. Change the angle above.",
  analysisOutOfDate: "The settings changed since the analysis. Run it again to update the carving.",
  sliderLowestEnd: "0",
  sliderHighestScore: (highestText: string) => `${highestText}, the highest of any voxel`,
  updateWhenThresholdChanges: "Update the carving automatically",
  carvingGroup: "Carving",
  updateWhenThresholdChangesHelp: "On: the carving is updated after every change of a carving rule. Off: press Update carving, under the steps or on the view.",
  updateCarving: "Update carving",
  // Under the pinned buttons once a carving update has finished, while its results are current.
  carvingUpdated: "Carving updated.",
  carvingUpdatedOf: (criterionNames: string) => `Carving updated: ${criterionNames}.`,
  // Why the build buttons wait while Carving is locked: a build would run the analysis first. With several criteria they name
  // the criterion whose analysis is missing or out of date instead (carvingWaitsForAnalysisOf, addTestSurfacesFirst).
  buildWaitsForAnalysis: "The settings changed. Run the analysis again before building.",
  // The same for the build pinned in Criteria, which shows before the first analysis and while a carving is not current.
  buildWaitsForFirstAnalysis: "Run the analysis before building",
  buildWaitsForCarving: "Update the carving before building",
  // Why a carving change of the selected criterion runs nothing while another criterion's analysis is out of date: the carving
  // run would trace that criterion first, which only Run analysis starts. The same while that criterion protects nothing.
  carvingWaitsForAnalysisOf: (criterionName: string) => `Run the analysis for ${criterionName} first`,
  addTestSurfacesFirst: (criterionName: string) => `Choose test surfaces for ${criterionName} first`,
  // The panel of a criterion that is off, in place of its carving rule
  criterionOffNote: "This criterion is switched off and has no effect on the envelope.",
  // The folded sections of a criterion's panel, each saying in one line what it holds while it is closed
  panelSectionTitles: { test_surfaces: "Test surfaces", settings: "Settings", carving: "Carving rule" },
  noTestSurfacesYet: "None yet",
  // The Settings section's line, closed, while the criterion's mode needs a weather file the project lacks
  needsWeatherFileSummary: "Needs a weather file",
  // Said to screen readers in the header of a closed section that has something to fix
  sectionNeedsAttention: "Needs attention",
  twoFileNames: (firstName: string, secondName: string) => `${firstName}, ${secondName}`,
  fileCount: (count: number) => `${count} ${count === 1 ? "file" : "files"}`,
  startingValues: "Defaults",
  settingsChanged: (count: number) => `${count} ${count === 1 ? "setting" : "settings"} changed`,
  performanceKeptSummary: (percentText: string) => `Performance to keep ${percentText}`,
  // A criterion whose config names a carving rule the app does not offer
  ruleFromConfigSummary: "Set in the config file",
  viewKeptSummary: (percentText: string) => `View kept ${percentText}`,
  requiredViewSummary: (percentText: string) => `Required view ${percentText}`,
  // A view criterion on the rule Whole view: every test point included, or those from a height up.
  wholeViewKeptSummary: "Whole view kept",
  wholeViewKeptFromSummary: (heightText: string) => `Whole view kept from ${heightText} up`,
  cutoffSummary: (cutoffText: string) => `Cutoff ${cutoffText}`,
  angleRuleSummary: "Removes everything above the planes",
  histogramTitle: "Voxel scores",
  histogramScaleLabel: "Count scale",
  logScale: "Log",
  linearScale: "Linear",
  // The histogram axis and the kept voxels legend: "Solar energy each voxel blocks, kWh".
  scoreOfModeWithUnit: (mode: string | null, unit: string) => {
    const score = mode !== null && Object.hasOwn(SCORE_OF_MODE, mode) ? SCORE_OF_MODE[mode] : "Score of a voxel";
    return unit ? `${score}, ${unit}` : score;
  },
  histogramKept: "Kept",
  histogramCarved: "Removed",
  histogramCarvedByCutoff: "Removed by the cutoff",
  histogramCarvedBySlope: "Removed by the slope limit",
  histogramBinRange: (lowerText: string, upperText: string, unit: string) => `${lowerText} to ${upperText}${unit ? ` ${unit}` : ""}`,
  histogramBinCounts: (kept: number, carved: number, bySlope: number | null = null) => (bySlope === null
    ? `${groupedDigits(kept)} kept, ${groupedDigits(carved)} removed`
    : `${groupedDigits(kept)} kept, ${groupedDigits(carved)} removed by the cutoff, ${groupedDigits(bySlope)} by the slope limit`),
  histogramDescription: (voxelCount: number, cutoffText: string) =>
    `Histogram of the scores of ${groupedDigits(voxelCount)} ${voxelCount === 1 ? "voxel" : "voxels"}, cutoff at ${cutoffText}. Use the arrow keys to read each bar.`,
  // The handle of the cutoff line on the histogram (a slider for the keyboard), and what it says of its value.
  cutoffHandle: "Cutoff",
  cutoffHandleValue: (cutoffText: string, keptText: string) => `${cutoffText}, keeps about ${keptText} of the volume`,
  // Under the histogram while the line shows a cutoff not run yet: dragged, or set in the form since the carving shown.
  cutoffPreview: (cutoffText: string, keptText: string) =>
    `Preview: a cutoff at ${cutoffText} keeps about ${keptText} of the volume, before the slope limit.`,
  // Under the chart of a weighted criterion while it shows a performance not carved yet: both figures are read from the curve.
  performancePreview: (performanceText: string, volumeText: string) => `Preview: performance ${performanceText}, volume about ${volumeText}.`,
  slopeLimitNote: (count: number) => `The slope limit also removed ${groupedDigits(count)} ${count === 1 ? "voxel" : "voxels"} below the cutoff.`,

  // Envelope and massing (two parts, each built on its own)
  buildEnvelope: "Build envelope",
  buildMassing: "Build massing",
  // The Develop workspace: its panel and its figures, numbers already formatted with their units
  developTitle: "Develop",
  // Under Develop's table: the area "% of site" is read against, and where it comes from when no site area is set
  developSiteArea: (areaText: string, isFootprint: boolean) =>
    isFootprint ? `Site area ${areaText}, the footprint of the maximum volume (no site area is set).` : `Site area ${areaText}.`,
  developSlopedGround: "On sloped ground the figures are approximate, because storeys are measured from the lowest point of the maximum volume.",
  developNotBuilt: "Build the massing to see its floor area.",
  keepSideChoices: { frontage: "Frontage", interior: "Interior" } as Record<string, string>,
  developPlotAreaFromSites: (area: string) => `Site area: ${area}, from the drawn sites`,
  plotAreaFootprint: "Maximum volume footprint",
  plotAreaTyped: "Custom site area",
  plotAreaFootprintIs: (area: string) => `${area}, the maximum volume's footprint.`,
  plotAreaFootprintAfterBuild: "The maximum volume's footprint, measured when the massing is built.",
  shapeStepNames: ["Most vertical (smallest footprint)", "Vertical", "Intermediate", "Spread", "Most spread (widest footprint the coverage limit allows)"],
  developMeter: "Floor area compared with the FAR limit",
  developLimit: "Limited by",
  developParts: { form: "Massing", received: "Received from other sites", room: "Unused in the envelope", outside: "Outside the envelope", beyond: "Outside the maximum volume",
                  transfer: "Transferable" } as Record<string, string>,
  developBalanceTitle: "Missing and unused floor area",
  developBalanceRows: { short: "Below FAR", extra: "Unused", transferable: "Transferable", received: "Received" },
  developSlowBuild: (seconds: string) => `Last build took ${seconds}`,
  // What the other sites already use: the limit that binds, else their floor area
  developTakenUp: { coverage: "all the site coverage that the rules permit", far: "all the floor area that FAR permits" } as Record<string, string>,
  // *sites* the names already joined ("Site 3 and Site 4"), *count* how many
  developEmptySites: (sites: string, count: number, taken: string | null, step: string | null) =>
    `${sites} ${count === 1 ? "has" : "have"} no floor area, because the other sites already use ${taken ?? "all the floor area"}. `
      + `Set Apply the rules to: Each site on its own${step === null ? "" : `, or set Vertical vs spread development to ${step}`}.`,
  developRebuild: "The settings changed. Build the massing again.",
  developTable: {
    // Each column's name and, under it, its unit a line each, as the cells give their figures (the floor area's follows the unit chosen)
    headers: [["", []], ["GFA", []], ["Footprint", ["m²", "% of site"]], ["Storeys", []], ["Height", ["m"]]] as [string, string[]][],
    floorHeader: { share: ["GFA", ["as % of FAR"]], far: ["FAR", []], m2: ["GFA", ["m²"]] } as Record<string, [string, string[]]>,
    rules: "Permitted by planning limits", envelope: "Maximum in the envelope", envelopeOnly: "Maximum in the envelope",
    within: "Within planning limits", form: "Massing",
    room: "Unused in the envelope", received: "Received from other sites", outside: "Outside the envelope", beyond: "Outside the maximum volume",
    plotShare: (share: string) => `${share} %`,
    farShare: (far: string) => `FAR ${far}`,
  },
  developResultsTable: "Floor area, footprint, storeys and height",
  // With drawn sites: one set of rules or a set per site, and whom one set applies to (rules_scope.ts)
  developRulesSetFor: "Set the rules for",
  developRulesAllSites: "All sites",
  developRulesPerSite: "Per site",
  developRulesApplyTo: "Apply the rules to",
  developRulesWhole: "The sites as a whole",
  developRulesEach: "Each site on its own",
  developEachSiteOwnArea: (area: string) => `Each site keeps to the rules on its own area (${area} in total)`,
  developSteps: { rules: "Rules", massing: "Massing", floorArea: "Floor area" },
  developPlotSummary: (far: string | null, coverage: string | null, height: string | null, eachSite: boolean) =>
    far === null && coverage === null && height === null ? "No limits"
      : [far === null ? "no FAR" : `FAR ${far}`, coverage === null ? "no coverage limit" : `coverage ${coverage} %`,
         height === null ? "no height limit" : `height ${height} m`, ...(eachSite ? ["on each site"] : [])].join(", "),
  developPlotSummaryPerSite: (count: number) => `Rules per site, ${count} ${count === 1 ? "site" : "sites"}`,
  shapeStepShortNames: ["Most vertical", "Vertical", "Intermediate", "Spread", "Most spread"],
  developFloorsSummary: (module: string, ground: string, upper: string) =>
    `${module} m module, ground floor ${ground} m, upper floors ${upper} m`,
  developNotBuiltShort: "Not built",
  developFloorAreaSummary: (reached: string, target: string | null) =>
    target === null ? `${reached} m² of floor` : `${reached} of ${target} m² permitted by FAR`,
  developSiteColumns: { site: "Site", far: "FAR", coverage: "Coverage, %", height: "Height, m" },
  developSiteRuleLabel: (site: string, rule: string) => `${rule} of ${site}`,
  developSitesTable: "Each site",
  developSiteResultColumns: { site: "Site", permits: "Permitted", buildable: "Massing", cut: "Outside the envelope", extra: "Unused",
                              received: "Received", limit: "Limit" },
  // The unit after each floor-area column of the sites' table; the permitted column gives m² or, in the other units, each site's FAR
  developUnitSuffix: { share: "%", far: "FAR", m2: "m²" } as Record<string, string>,
  developPermitsColumn: { share: ["FAR", []], far: ["FAR", []], m2: ["Permitted", ["m²"]] } as Record<string, [string, string[]]>,
  developUnits: { share: "% of FAR", far: "FAR", m2: "m²" } as Record<string, string>,
  developUnitsLabel: "Floor areas in",
  developOfFar: (share: string) => `${share} of FAR`,
  developMeterLabel: "Massing",
  developMeterLabelReceived: "Massing with floors received",
  developMeterBuiltFar: (far: string) => `FAR ${far}`,
  developMeterOf: { share: "of permitted", far: (far: string) => `of ${far} permitted`, m2: (area: string) => `of ${area} permitted` },
  developMeterMark: "Permitted",
  developFarMet: "FAR reached",
  developFarMetHelp: "A difference smaller than one grid module, or than 0.5 % of the permitted floor area, counts as reached.",
  developLimitedBy: (limit: string) => `Limited by ${limit}`,
  developTransfer: "Transfer development where the envelope allows it",
  developReceivers: "Receiving sites",
  developStepsTitle: "Vertical vs spread",
  developStepCurrent: "current",
  developStepPick: "Click to build this option",
  developStepAxis: ["Vertical", "Spread"],
  developStepsTable: "Options from vertical to spread development, with the same rules",
  developStepRows: { floor: "GFA", storeys: "Storeys", coverage: "Coverage", footprint: "Footprint, m²" },
  developStoreyHead: "Storey",
  developFloorHead: { share: "GFA as % of FAR", far: "FAR", m2: "GFA, m²" } as Record<string, string>,
  developStoreysTitle: "Storeys",
  developNoFar: "no limit",
  developLimitNames: { far: "FAR", coverage: "coverage", height_limit: "height limit", envelope: "envelope" } as Record<string, string>,
  developLimitPhrases: { far: "FAR", coverage: "coverage", height_limit: "the height limit", envelope: "the envelope" } as Record<string, string>,
  noLimitShort: "none",
  developAllSites: "All sites",
  grossFloorArea: "Gross floor area",
  storeys: "Storeys",
  envelopeVolume: "Envelope volume",
  maximumVolumeMeasured: "Maximum volume",
  maximumVolumeMeasuredHelp: "Maximum volume before carving, measured in voxels.",
  envelopeVolumeHelp: "Measured from the remaining voxels, without the small pieces that were removed. Smoothing does not change it.",
  floorAreaPerStorey: "Floor area per storey",
  storeyColumns: { storey: "Storey", bottom: "Bottom, m", top: "Top, m", area: "Area, m²" },
  storeyRowLabel: (storeyNumber: number) => (storeyNumber === 1 ? "1, ground" : String(storeyNumber)),
  totalRow: "Total",
  // Under a part built from a carving or from settings of its own that changed since.
  outOfDateForSettings: "Out of date",
  openRunReport: "Open the run report",
  // The line in Envelope and Develop once their part is built: every file to take away is in the Outputs workspace
  filesInOutputs: "Download files in Outputs",
  // The run's reason names the mesh format, held in Outputs: the button that goes there, on that field
  openOutputs: "Open Outputs",
  runReportTitle: "Run report",
  downloadReport: "Download",
  printReport: "Print or save as PDF",
  downloadReportWord: "Download Word",
  downloadReportHtml: "Download HTML",
  reportWordFailed: "Could not write the Word file. Try again, or download the HTML file.",
  reportLoading: "Preparing the report…",
  reportUnwritable: "Could not prepare the report because the project could not be read. Try again.",
  closePanel: "Close",

  // Export
  envelopeMeshDownload: "Envelope",
  // Beside the envelope file when the format chosen since was stored without a build (Carving was locked).
  envelopeBuiltInOtherFormat: (builtFormatName: string, chosenFormatName: string) =>
    `Saved as ${builtFormatName}. The next envelope build saves ${chosenFormatName}.`,
  massingMeshDownload: "Massing",
  // Beside the massing file when the format chosen since was stored without a build (Carving was locked).
  massingBuiltInOtherFormat: (builtFormatName: string, chosenFormatName: string) =>
    `Saved as ${builtFormatName}. The next massing build saves ${chosenFormatName}.`,
  massingJsonDownload: "Massing data",
  settingsDownload: "Settings",
  projectZipDownload: "Whole project",
  outputsModelsTitle: "3D models",
  outputsDataTitle: "Data",
  projectReportTitle: "Report",
  openReport: "Open report",
  generateReport: "Generate report",
  generateReportAgain: "Generate again",
  reportWrittenAt: (time: string) => `Generated at ${time}. Later changes are not in it.`,
  reportWaitsForModel: "The 3D model is still loading",
  // The view of the report's 3D pictures
  reportViewLabel: "3D view",
  reportViewHelp: "The report's 3D pictures are taken from this view. Turn the model until the side that matters faces you, then click Use current view.",
  reportViewFrom: (side: string) => `From the ${side}`,
  reportViewFromAbove: "From above",
  reportViewStandard: (view: string) => `${view} (standard)`,
  useCurrentView: "Use current view",
  resetReportView: "Reset",
  downloadFile: (name: string, fileType: string) => `Download ${name} (${fileType})`,
  outOfDateFile: "Out of date",

  // Under the maximum volume file once the project has carved further: the plain mode names in the order they carved it, joined by ", then ".
  carvedBy: (modesInOrder: string) => `Carved by ${modesInOrder}. The earlier maximum volumes are kept in the ` +
    "project folder, in inputs/earlier_max_volumes.",

  // Settings form. The labels, units and help texts of the settings are in settings_form/setting_presentation.json.
  moreSettingsOfGroup: {
    "When": "More sun settings",
    "Mode specific": "More mode settings",
    "Detail": "More detail settings",
    "How much to carve": "More carving settings",
    "Envelope": "More envelope settings",
    "Building massing": "More massing settings",
  },
  // The fold of a group that shows no essential setting where it is drawn (a criterion's Detail: the rays per sky patch only).
  foldedGroupTitles: {
    "Mode specific": "More mode settings",
    "Detail": "Detail settings",
  },
  aboutSetting: (settingLabel: string) => `About ${inSentence(settingLabel)}`,
  configNameAndDefault: (configName: string, defaultText: string): MessagePart[] =>
    ["Config name: ", { code: String(configName) }, `, default ${defaultText}`],
  analysisPeriodConfigNames: "start_month ... end_hour",
  gridSize: (voxelsPerSide: number, totalVoxels: number) => `${groupedDigits(voxelsPerSide)} voxels per side, ${groupedDigits(totalVoxels)} in total`,
  // Under Voxel size after a run: the grid, then how long the last run's scoring took on this machine and a rough time at this size.
  gridSizeAndScoring: (gridText: string, scoringText: string) => `${gridText}. ${scoringText}`,
  lastScoring: (secondsText: string) => `The last analysis took ${secondsText}`,
  lastScoringAndEstimate: (secondsText: string, estimateText: string) => `The last analysis took ${secondsText}. At this size it would take about ${estimateText}`,
  // The grid line while the voxel size shown was refused: the grid is the one of the voxel size last saved.
  gridSizeAtSavedVoxelSize: (voxelSizeText: string, voxelsPerSide: number, totalVoxels: number) =>
    `Grid at the saved voxel size of ${voxelSizeText}: ${groupedDigits(voxelsPerSide)} voxels per side, ${groupedDigits(totalVoxels)} in total`,
  // Under Voxel size: the sample spacing the engine uses on the test surfaces, half the voxel size (resolve_grid_step).
  testSurfacesSampledEvery: (sampleSpacing: number) => `Test surfaces sampled every ${withUnit(formattedNumber(sampleSpacing), "m")}`,
  // Errors of the whole config, said under the settings they name; the engine's own words are for the YAML.
  dayNotInMonth: (dayName: string, day: number, monthName: string, daysInMonth: number) =>
    `${monthName} has ${daysInMonth} days, so the ${inSentence(dayName)} cannot be ${day}.`,
  periodIncomplete: (modeName: string) => `${modeName} needs the whole analysis period: every day, month and hour.`,
  settingProblem: (settingLabel: string, message: string) => `${settingLabel}: ${message}`,
  automatic: "automatic",
  // An empty slider, to a screen reader: automatic, and the number the engine uses for it ("automatic, 75 °").
  automaticValue: (valueText: string) => `automatic, ${valueText}`,
  // What an empty setting does in the open mode, in its tooltip: the engine's automatic value there.
  emptyMeansInMode: (valueText: string, modeName: string) => `If empty in ${modeName}: ${valueText}.`,
  // A number refused in its field: what to use instead. An exclusive bound is not allowed itself ("above 0").
  useNumberInRange: (lower: { value: number; exclusive: boolean } | null, upper: { value: number; exclusive: boolean } | null) => {
    if (lower !== null && upper !== null) {
      if (lower.exclusive) return `Use a number above ${lower.value}${upper.exclusive ? ` and below ${upper.value}` : `, up to ${upper.value}`}.`;
      return upper.exclusive ? `Use ${lower.value} or more, below ${upper.value}.` : `Use ${lower.value} to ${upper.value}.`;
    }
    if (lower !== null) return lower.exclusive ? `Use a number above ${lower.value}.` : `Use ${lower.value} or more.`;
    return upper!.exclusive ? `Use a number below ${upper!.value}.` : `Use ${upper!.value} or less.`;
  },
  useWholeNumber: "Use a whole number.",
  switchedOn: "on",
  switchedOff: "off",
  monthNames: MONTH_NAMES,
  // The six period settings by name, for the engine's messages about them (engine_errors.ts).
  periodFieldNames: {
    start_day: "Start day", start_month: "Start month", start_hour: "Start hour",
    end_day: "End day", end_month: "End month", end_hour: "End hour",
  },
  // The analysis period control: the month marks of the year strip, its four handles, what they say to a screen reader
  // and what their bubbles show ("21 Dec", "10 h"), the presets, and the notes under the strips.
  monthInitials: MONTH_ABBREVIATIONS.map((abbreviation) => abbreviation[0]),
  periodHandleNames: { start_date: "Start date", end_date: "End date", start_hour: "Start hour", end_hour: "End hour" },
  periodDateSpoken: (month: number, day: number) => `${day} ${MONTH_NAMES[month - 1]}`,
  periodHourSpoken: (hour: number) => `${hour}\u00a0h`,
  typeADate: "Click to type a date, as 21 Dec or 21/12, then press Enter",
  typeAnHour: "Click to type an hour from 0 to 23, then press Enter",
  periodDateOnBubble: (month: number, day: number) => `${day} ${MONTH_ABBREVIATIONS[month - 1]}`,
  periodPresets: "Presets",
  // The cold period of the weather file, a preset of Solar heating: the longest run of days whose
  // month-around mean temperature is below the balance temperature minus the dead band.
  coldPeriodPreset: "Cold period from the weather file",
  coldPeriodPresetWithDates: (startText: string, endText: string) => `Cold period: ${startText} to ${endText}`,
  // Under the strips: the last date and the last hour count.
  periodCounts: (days: number, hoursPerDay: number) =>
    `${groupedDigits(days)} ${days === 1 ? "day" : "days"}, ${hoursPerDay} ${hoursPerDay === 1 ? "hour" : "hours"} a day`,
  anglesPerDirectionSummary: "One angle per direction",
  coldPeriodNeedsWeatherFile: "Add a weather file to find its cold period.",
  coldPeriodFinding: "Finding the cold period of the weather file.",
  coldPeriodFound: (startDay: number, startMonth: number, endDay: number, endMonth: number, baseText: string) =>
    `Cold period in the weather file (monthly mean below ${baseText}): ` +
    `${startDay} ${MONTH_ABBREVIATIONS[startMonth - 1]} to ${endDay} ${MONTH_ABBREVIATIONS[endMonth - 1]}.`,
  coldPeriodNone: (baseText: string) => `No month in the weather file has an average temperature below ${baseText}.`,
  coldPeriodFailed: (reason: string) => `The cold period cannot be found. ${reason}`,
  // Said after the line above in an energy-weighted criterion, which does not count the cold hours.
  temperatureText: (degrees: number) => `${Number(degrees.toFixed(1))} °C`,
  periodPresetNames: { winter_solstice: "21 December", summer_solstice: "21 June", heating_season: "Heating season, October to April", whole_year: "Whole year" },
  // The heating season preset where the weather file is in the southern hemisphere.
  southernHeatingSeasonPresetName: "Heating season, April to October",
  // The notice of a weather file added or replaced in this session (settings_form/weather_change_notice.ts), over the criterion's settings in Criteria.
  periodDates: (startMonth: number, startDay: number, endMonth: number, endDay: number) => periodDatesInWords(startMonth, startDay, endMonth, endDay),
  weatherChangeColdPeriod: (location: string | null, coldPeriodDatesText: string, periodDatesText: string) =>
    `The cold period in the new weather file${location === null ? "" : ` (${location})`} is ${coldPeriodDatesText}. ` +
    `The analysis period is ${periodDatesText}.`,
  useColdPeriodButton: "Use the cold period",
  weatherChangeOtherHemisphere: (location: string | null, hemisphere: "northern" | "southern", shiftedPeriodText: string) =>
    `The new weather file${location === null ? "" : ` (${location})`} is in the ${hemisphere} hemisphere, where winter is from ${hemisphere === "southern" ? "June to August" : "December to February"}. ` +
    `Shift the analysis period by six months, to ${shiftedPeriodText}?`,
  // The same, when a typed location (or the weather file's, taken again) moves the site to the other hemisphere
  siteOtherHemisphere: (hemisphere: "northern" | "southern", shiftedPeriodText: string) =>
    `The site is in the ${hemisphere} hemisphere, where winter is from ${hemisphere === "southern" ? "June to August" : "December to February"}. ` +
    `Shift the analysis period by six months, to ${shiftedPeriodText}?`,
  shiftBySixMonthsButton: "Shift by six months",
  keepAnalysisPeriodButton: "Keep",
  keepAnalysisPeriodName: "Keep the analysis period",
  periodNotSet: "Not set yet",
  // Under the strips, for a period stored as one date with hours across midnight: "Every day, 22 to 2 h: ...".
  periodRunsEveryDay: (periodWords: string) =>
    `${periodWords}. Because the hours cross midnight and the period has a single date, the analysis uses every night of the year. If you change the period, it uses a single night.`,
  oneAngle: "One angle",
  oneAnglePerDirection: "One per direction",
  compassDirections: ["N", "NE", "E", "SE", "S", "SW", "W", "NW"],
  angleTowards: (direction: string) => `Plane angle for test surfaces facing ${direction}`,
  // The plane typed as an angle or as a height-to-width ratio ("1.5 : 1"), which the app turns into the angle
  planeGivenAs: "How the plane is given",
  planeGivenAsAngle: "As an angle",
  planeGivenAsRatio: "As height to width",
  ratioTowards: (direction: string) => `Height to width for test surfaces facing ${direction}`,
  ratioToOne: ": 1",
  ratioAsAngle: (angle: number, unit: string) => `= ${angle}${unit}`,
  sunStepsOption: (stepsPerHour: number) =>
    stepsPerHour === 1 ? "1 per hour" : stepsPerHour === 60 ? "60 per hour (every minute)" : `${stepsPerHour} per hour (every ${60 / stepsPerHour} minutes)`,
  meshFormatNames: { ply: "PLY", obj: "OBJ", stl: "STL", glb: "GLB" },
  timeBasisChoices: { standard: "Standard time", daylight_saving: "Daylight saving time", solar: "Solar time" },
  raysPerPatchChoices: { "1": "1, at the patch center", "4": "4, spread over the patch", "9": "9, spread over the patch", "16": "16, spread over the patch" },
  // The two rules of a view criterion
  carvingRuleChoices: { view_from_height: "Whole view", view_kept: "Share of the view" },
  // Under Whole view with a height above 0, in the main view: the height in use, with the test points counted when the results are in date.
  countingFrom: (heightText: string) => `Test points included from ${heightText} up`,
  countingFromOf: (heightText: string, counted: string, total: string) => `Test points included from ${heightText} up: ${counted} of ${total}`,
  changeCountedFrom: "Change",
  changeCountedFromName: "Change the lowest height of the included test points",
  // The last sentence of the height's help (setting_presentation.json), and the same with the elevation of the lowest test point of the last analysis.
  countedFromDatum: "Heights are measured from the lowest test point of this criterion.",
  countedFromDatumAt: (elevationText: string) => `Heights are measured from the lowest test point of this criterion (elevation ${elevationText} in the model).`,
  // A view criterion whose config names a rule the app does not offer (a cutoff).
  viewRuleFromConfig: "The carving rule of this criterion was set in its config file. Choose a rule here to replace it.",
  // A weighted criterion whose config holds a cutoff: its number field is empty
  cutoffFromConfig: "This criterion carves at a score cutoff set in its config file. Set a performance here to replace it.",
  // One whose config holds another rule, which the engine refuses: its number field is empty too
  ruleNotUsable: "This criterion has a carving rule that no longer exists or does not fit its mode. Set a performance here to replace it.",
  // The engine's refusals of a carving rule and of the carve amount an earlier version stored (settings_form/engine_errors.ts)
  removedCarvingRule: "The carving rule stored for this criterion no longer exists. Set a performance to keep to replace it.",
  // The same in a Sun hours criterion, whose rule is a cutoff, and in a view criterion, which has two rules to choose from
  removedCarvingRuleOfCutoff: "The carving rule stored for this criterion no longer exists. Set Shade allowed per voxel to replace it.",
  removedCarvingRuleOfView: "The carving rule stored for this criterion no longer exists. Choose Whole view or Share of the view to replace it.",
  // The reset is for a project made from an example alone, as the help says, by the name of its command (resetProjectToExample)
  removedCarveAmount: "This criterion still has a carve amount from an earlier version, which no longer exists. If the project was made from an example, "
    + "Reset to the example in its menu replaces it by a fresh copy. Otherwise see Earlier projects in the help for how to take the old setting out.",
  // The results of a view criterion (criteria/ViewKeptResults.tsx)
  viewKeptResults: {
    viewKept: "View kept",
    // The notes under the view kept, in the result block: the share before this criterion carved, and the test points left without a view
    beforeCarving: (beforeText: string) => `${beforeText} before carving`,
    pointsWithoutView: (without: string, all: string) => `${without} of ${all} test points have no view`,
    // The help of View kept; *metricName*: the measure as Simulate names it, null without one
    viewKeptHelp: (metricName: string | null) =>
      `The view from the test surfaces that remains, as a share of their view with the site empty.${metricName === null ? "" : ` Measure in Simulate: ${metricName}.`}`,
    byRegion: "By feature",
    regionColumn: "Feature",
    keptColumn: "Kept",
    beforeColumn: "Before",
    byHeight: "By height above the lowest test point",
    band: (from: string, to: string) => `${from} to ${to} m`,
    bandBar: (band: string, kept: string, before: string) => `${band}: kept ${kept}, before carving ${before}`,
    noView: "No view from these test points",
    none: "–",
    details: "Details",
    cells: "Cells",
    cellSize: "Cell size",
    cellSizeWanted: "Cell size for one voxel",
    metres: "m",
    degrees: "°",
    existingBuildingsDoNotHide: "Views hidden by existing buildings are included",
    // The first note under the view kept, which is the share reached. Under "Whole view": that the figure is of every test point (from 0),
    // or the points counted from a height up and what they keep. Under "Share of the view": the share required.
    ofAllPoints: (points: string) => `of all ${points} test points`,
    countedPoints: (from: string, points: string, total: string, kept: string) => `View kept of the ${points} test points from ${from} up (of ${total}): ${kept}`,
    countedPointsNoView: (from: string) => `No feature is visible from the test points at ${from} or higher`,
    required: (requiredText: string) => `Required ${requiredText}`,
  },
  // What differs when the criterion looks at view targets (criteria/ViewKeptResults.tsx): a view target is a region, and the surface of the
  // view targets stands where the view stood.
  viewKeptResultsOfTargets: {
    byRegion: "View target",
    regionColumn: "View target",
    // No measure in Simulate reads the view targets, so the help names none
    viewKeptHelp: (_metricName: string | null) => "The surface of the view targets that the test surfaces still see, as a share of what they see with the site empty.",
    countedPoints: (from: string, points: string, total: string, kept: string) => `Surface of the view targets visible from the ${points} test points from ${from} up (of ${total}): ${kept}`,
    countedPointsNoView: (from: string) => `No view target is visible from the test points at ${from} or higher`,
  },
  // The chart of the view and the volume kept along a view rule's value (ViewCurveChart).
  viewCurve: {
    title: "View and volume kept",
    chartLabel: (against: string) => `View kept and volume kept against ${against}`,
    againstHeight: "the lowest height of the included test points",
    againstShare: "the required share of the view",
    axisHeight: "Lowest height of the included test points, m",
    axisShare: "Required share of the view, %",
    viewLine: "View",
    volumeLine: "Volume",
    chosenAt: (value: string) => `Selected: ${value}`,
    beforeSlopeLimit: "Calculated before the slope limit, which removes slightly more volume.",
    heightColumn: "Height, m",
    shareColumn: "Required share of the view",
    viewColumn: "View kept",
    volumeColumn: "Volume kept",
  },
  // The chart's wording under the share rule when the criterion looks at view targets (ViewCurveChart)
  viewCurveOfTargets: {
    againstShare: "the required share of the view targets' surface",
    axisShare: "Required share of the view targets' surface, %",
    shareColumn: "Required share of the view targets' surface",
  },
  // What a criterion's carving gives, the same block for every kind of criterion (criteria/ResultBlock.tsx): its heading, and the Volume
  // row with the bar of the maximum volume in parts.
  resultBlock: {
    heading: "With current settings",
    volume: "Volume",
    ofMaximumVolume: "of the maximum volume",
    ofMaximumVolumeAndReceived: (receivedText: string) => `of the maximum volume; ${receivedText} of what the earlier criteria left`,
    // The parts of the bar, each with its share ("28.0 %"): in the key under the bar, and in what the bar says to a screen reader
    volumeParts: {
      kept: (shareText: string) => `kept ${shareText}`,
      removedByRule: (shareText: string) => `removed ${shareText}`,
      removedBySlopeLimit: (shareText: string) => `slope limit ${shareText}`,
      removedByEarlierCriteria: (shareText: string) => `earlier criteria ${shareText}`,
    },
    volumeBarLabel: (partTexts: readonly string[]) => `Of the maximum volume: ${partTexts.join(", ")}.`,
  },
  // What the carving of a weighted criterion gives (criteria/PerformanceResults.tsx): the Performance row of the result block, whose large
  // figure is the share reached.
  performanceResults: {
    performance: "Performance",
    // The note under the share reached: the share required ("70 %") and, where there is one to say, how the carving met it
    required: (requiredText: string) => `Required ${requiredText}`,
    // The least carving already gives the share, so no score is cut (the engine's outcome "already_there")
    requiredAlreadyThere: (requiredText: string) => `Required ${requiredText}, already reached`,
    requiredNotReached: (requiredText: string) => `Required ${requiredText}, not reached: this is the most a cut gives`,
    beforeCarving: (beforeText: string) => `${beforeText} before carving`,
    // In place of the figures, for a criterion whose analysis is from before they were reported
    olderAnalysis: "Run the analysis again to see what this setting gives.",
    // The fold under the figures that holds the histogram of the scores
    details: "Details",
    // The help of Performance, which holds what the panel does not say in a sentence. *metricName*: the measure of the criterion's mode as
    // Simulate names it, null while the names are not read yet; *last*: no later criterion removes more volume; *outcome*: how the carving met
    // the share required (null for a carving that was asked none), which says why the share reached is not exactly that one
    performanceHelp: (metricName: string | null, last: boolean, outcome: "reached" | "already_there" | "not_reached" | null) =>
      "What reaches the test surfaces, as a share of what they would receive with the site empty."
      + " Before carving is the same share with the volume this criterion starts with."
      + `${outcome === "reached" ? " Only whole voxels are removed, so the share reached is close to the one required, but rarely equal: at most 0.1 point below it, or a little above." : ""}`
      + `${outcome === "already_there" ? " The share required needed no voxels removed for their score; a slope limit can still raise the performance." : ""}`
      + `${last ? "" : " Later criteria can only raise it."}`
      + `${metricName === null ? "" : ` Measure in Simulate: ${metricName}.`}`,
  },
  // The chart of the performance against the volume (criteria/PerformanceChart.tsx): its axes, also the columns of its table, and the handle
  performanceChart: {
    // *volumeText*: null where the volume of the setting is not known
    chartLabel: (performanceText: string, volumeText: string | null) =>
      `Performance against volume. Selected: performance ${performanceText}${volumeText === null ? "" : `, volume ${volumeText}`}.`,
    handleValue: (performanceText: string, volumeText: string | null) => `Performance ${performanceText}${volumeText === null ? "" : `, volume ${volumeText}`}`,
    // The volume of a preview, read from the curve
    aboutVolume: (volumeText: string) => `about ${volumeText}`,
    performance: "Performance",
    volume: "Volume",
    // The name of the handle, the word the chart of a view criterion has for the value its rule is set to ("Selected: 80 %")
    setting: "Selected",
  },
  // The balance temperature strip: the names of its two handles, the two ends of the dead band.
  balanceLowerEnd: "Useful below",
  balanceUpperEnd: "Overheating above",
  // Without harm counted the strip has one handle, and the setting is named and explained by it.
  balanceSunCountsBelow: "Sun useful below",
  balanceSunCountsBelowHelp: "Sun is useful in hours colder than this temperature. Warmer hours are not included. Set it slightly below the " +
    "balance temperature of the building, which is typically 12 °C for offices and 18 °C for homes.",

  // Input files changed in the project folder from outside the app, or missing from it (the stage status lists them).
  inputFileInRole: (fileName: string, role: string) => `${fileName} (${INPUT_ROLE_WORDS[role] ?? role})`,
  inputFilesChangedInFolder: (files: string) =>
    `Changed in the project folder: ${files}. The app now uses the new version. Results from the previous version are out of date.`,
  inputFilesMissingFromFolder: (files: string) => `Missing from the project folder: ${files}. Restore the files or remove them here before the next run.`,
  dismissInputChanges: "OK",

  // The 3D view
  layerNames: {
    max_volume: "Maximum volume",
    base_volume: "Base volume",
    test_surfaces: "Surface sets",
    skipped_surfaces: "Skipped test surfaces",
    context: "Context",
    terrain: "Terrain",
    base_image: "Base image",
    kept_voxels: "Kept voxels",
    carved_voxels: "Removed voxels",
    carved_by_criterion: "Removed voxels, by criterion",
    sun_path: "Sun path",
    sky_dome: "Sky dome",
    view_features: "Distant features",
    view_targets: "View targets",
    view_stroke: "Stroke being drawn",
    view_pointer: "Square under the pointer",
    set_highlight: "Highlighted surface set",
    envelope: "Envelope",
    building_massing: "Massing",
    massing_room: "Unused in the envelope",
    massing_received: "Received from other sites",
    massing_outside: "Outside the envelope",
    study_values: "Study values",
    inspect_surfaces: "Surface orientation",
    sun_study: "Annual sun path",
  },
  // The tooltip and accessible description of a set's row under "Surface sets" in the layers menu: how the criterion in question uses the
  // set (SetUse of viewer_overlays/viewer_pane_types.ts, which this top-level file does not import); with none, the set's name.
  surfaceSetUse: (setName: string, use: "test_surface" | "view_target" | "unused" | "plain", criterionName: string | null) => (
    use === "plain" || criterionName === null ? setName
      : use === "test_surface" ? `${setName}: test surface of ${criterionName}`
        : use === "view_target" ? `${setName}: view target of ${criterionName}` : `${setName}: not used by ${criterionName}`),
  carvedByCriterionMissing: "Available when all active criteria have a result.",
  noResultForStage: "No result yet, because the last run stopped before this step",
  skyDomeUnreadable: "The sky dome of this result could not be read. Its file may be damaged. Change a setting and run the analysis again to replace it.",
  skippedSurfaceCount: (count: number) => `${count} ${count === 1 ? "surface" : "surfaces"}`,
  skippedSurfaceReasons: { "non-planar": "not flat", "no samples": "without test points", degenerate: "no area", overlapping: "with overlapping triangles" } as Record<string, string>,
  /** The line under the layer: how many surfaces protect nothing; *why* counts them by reason. */
  skippedSurfacesLine: (skipped: number, surfaceCount: number, why: string) => `${skipped} of ${surfaceCount} surfaces not protected: ${why}.`,
  edgeStripCarriedOver: (metres: number) => `Lower weight near edges (${metres} m, set in Night cooling) applies here too. Switch to Night cooling to change it.`,
  resultUnreadable: "This result could not be read. Its file may be damaged. Change a setting and run again to replace it.",
  viewerNeedsWebGl: "The 3D view cannot start because this browser cannot use WebGL here, for example over a remote desktop, or when " +
    "the graphics card is blocked. The panel on the left still works. To see the 3D view, open this page in another browser or at the computer itself.",
  layers: "Layers",
  // The Backdrop button of the view's toolbar and its panel
  backdrop: "Backdrop",
  backdropHint: "Show or hide the base image, the sky dome and the distant features",
  backdropTransparency: (layer: string) => `${layer} transparency`,
  backdropNoBaseImage: "Add a base image in Inputs, under Base image.",
  backdropNoSkyDome: "No sky dome in this view.",
  backdropDistantFeaturesNeedVolume: "The distant features are drawn around the maximum volume. Add one in Inputs, under Site.",
  backdropNoDistantFeatures: "No distant features yet. Draw them in Inputs, under Distant features.",
  layerPartsFold: (layer: string) => `Show each of the ${inSentence(layer)}`,     // the button that folds the rows under a layer (the sets under Surface sets)
  layerAbout: (layer: string) => `About ${layer}`,               // the (i) that shows a layer's note
  voxelCount: (count: number) => `${groupedDigits(count)} ${count === 1 ? "voxel" : "voxels"}`,
  storeyCount: (count: number) => `${count} ${count === 1 ? "storey" : "storeys"}`,
  skyPatchCount: (count: number) => `${count} patches`,
  inspectSurfaceCount: (count: number) => `${groupedDigits(count)} ${count === 1 ? "surface" : "surfaces"}`,
  studyPointCount: (count: number) => `${groupedDigits(count)} ${count === 1 ? "point" : "points"}`,
  outOfDate: "out of date",
  viewEmpty: "3D view, empty.",
  viewShowing: (layerList: string) => `3D view showing: ${layerList}.`,
  hourLabel: (hour: number) => `${hour}\u00a0h`,
  storeyLabel: (storeyNumber: number) => `Storey ${storeyNumber}`,
  northLetter: "N",
  compassRingLetters: ["N", "E", "S", "W"],       // clockwise from north, every 90 degrees on the compass ring
  scaleBar: (length: string) => `0 to ${length}\u00a0m`,
  lengthInMetres: (length: string) => `${length}\u00a0m`,
  compass: "Compass. Show the top view with north up",
  axisGizmo: "Axes: X, Y and Z",
  frameAll: "Frame all",
  topView: "Top view with north up",
  // The ground aid button names the aid it switches to: off, ground grid and compass ring follow each other in a cycle
  groundAidSwitchTo: { grid: "Show the ground grid", compass_ring: "Show the compass ring", off: "Hide the compass ring" },
  keptVoxelsPlain: "Kept voxels",
  keptVoxelsCastNoShade: "Kept voxels cast no shade in the period.",
  flatPanelsHint: "Flat surfaces only.",
  // An example's card: what it shows and holds (its description, which starts with what it shows), then the criterion it carves by
  keptVoxelsNote: (cutoff: string) => `Kept voxels. Voxels with a score above ${cutoff} were removed.`,
  // A view criterion on the rule Whole view: the voxels carry the height of the highest test point they block, not a score.
  keptVoxelsHeightTitle: "Highest test point each voxel blocks, m",
  // Under the surface sets in the layers menu while a view criterion counts its test points from a height.
  testSurfacesNotCounted: "Gray parts are not included",
  keptVoxelsHeightNote: (height: string) => `Kept voxels. Voxels that block a test point at ${height} or higher were removed.`,
  keptVoxelsSingleValue: (valueWithUnit: string) => `All kept voxels: ${valueWithUnit}`,
  thinnedVoxels: (step: number) => `Showing 1 of every ${groupedDigits(step)} voxels`,
  sunPathLegend: (days: string, hours: string) => `Sun path, ${days}; sun at ${hours}\u00a0h`,
  skyDomeLegend: (mode: string | null) => (mode !== null && Object.hasOwn(SKY_PATCH_WEIGHT_OF_MODE, mode)
    ? SKY_PATCH_WEIGHT_OF_MODE[mode] : "Sky patch weight"),
  studySkyDomeLegend: (metric: string | undefined) => (metric !== undefined && Object.hasOwn(STUDY_SKY_PATCH_VALUE_OF_METRIC, metric)
    ? STUDY_SKY_PATCH_VALUE_OF_METRIC[metric] : "Sky patch weight"),
  carvedByCriterionLegend: "Removed voxels, by criterion",
  massingLegend: { title: "Massing", form: "Massing", room: "Unused in the envelope", received: "Received from other sites", outside: "Permitted, outside the envelope" },
  legend: "Legend",
  // Simulate's sun tool (the Sun panel) and the hours in shade on the view.
  sunToolTitle: "Sun",
  sunToolNoLocation: "Set the location or add a weather file in Inputs to see the sun.",
  sunToolDay: "Day",
  sunToolClock: "Clock",
  sunToolTimeBases: { standard: "Local standard time", solar: "Local solar time", daylight_saving: "Local daylight saving time" } as Record<string, string>,
  sunToolShow: "Show",
  sunToolViews: { none: "Sun path only", shadows: "Sun path and shadows" } as Record<string, string>,
  sunToolHint: "Show the sun path and the shadows at a chosen time",
  sunToolClose: "Close the sun tool",
  studySkyDomeNeedsRun: "Run the study again to see its sky dome.",
  sunToolMoment: "Date and time of the shadows",
  sunToolKeyDays: "Equinoxes and solstices",
  sunToolDayName: (day: number, month: number) => `${day} ${MONTH_ABBREVIATIONS[month - 1]}`,
  sunToolTime: "Time",
  sunToolSunAt: (altitude: string, azimuth: string) => `Sun ${altitude}° above the horizon, ${azimuth}° from north`,
  sunToolBelowHorizon: "The sun is below the horizon.",

  // Which hours count in Solar heating, and the typical building an energy-weighted criterion counts them by: the switch and
  // the box in the criterion's Settings, and the window where the building is edited and calculated.
  whichHoursCount: "Useful hours",
  whichHoursCountChoices: { cold_hours: "Cold hours", energy_weighted: "Energy-weighted" },
  energyWeightedSummary: (summary: string) => `Energy-weighted, ${summary}`,
  whichHoursCountHelp: "Cold hours: sun is useful in hours colder than the balance temperature. Energy-weighted: each hour is weighted by " +
    "the heating energy that the sun saves in a typical building, from an hourly simulation of one room.",
  typicalBuilding: "Typical building",
  typicalBuildingStates: { current: "Calculated", out_of_date: "Changed since it was calculated", missing: "Not calculated yet" },
  // Under the state while the weights are not current: the run does it on its own.
  typicalBuildingRunCalculates: "It is calculated when you run the analysis.",
  typicalBuildingReading: "Reading the typical building",
  editBuilding: "Edit building",
  // A project has no typical building until one is chosen from the library.
  noBuildingChosen: "None chosen",
  chooseBuilding: "Choose building",
  chooseBuildingToRun: "Choose one from the library to run the analysis.",
  closeTypicalBuilding: "Close",
  done: "Done",
  // The library of typical buildings, at the top of the sheet: the examples in the groups the service names, then the user's own.
  typicalBuildingLibrary: "Library",
  ownBuildings: "Your buildings",
  // What the building is, in the library section's line and the box in Settings.
  changedFrom: (entryName: string) => `Changed from ${entryName}`,
  goneFromLibrary: (entryName: string) => `${entryName}, no longer in the library`,
  notFromLibrary: "Not from the library",
  libraryChooseNote: "If you choose a building, its values replace the ones below.",
  libraryChooseFirst: "The project has no typical building yet. Choose one, then change its values if needed.",
  saveToLibrary: "Save to library",
  saveAsNew: "Save as new",
  exampleCannotChange: (entryName: string) => `${entryName} is a built-in example. Use Save as new to keep these values.`,
  renameLibraryEntry: (entryName: string) => `Rename ${entryName}`,
  deleteLibraryEntry: (entryName: string) => `Delete ${entryName}`,
  rename: "Rename",
  delete: "Delete",
  save: "Save",
  libraryEntryName: "Name",
  libraryEntryNeedsName: "Give the building a name.",      // the service's words for an empty name
  deleteLibraryEntryTitle: "Delete building",
  deleteLibraryEntryExplanation: (entryName: string) => `${entryName} will be removed from the library. Projects that use it keep their own copy.`,
  // The groups of the sheet: Use, Fabric and Summer shading, then under Advanced, Room, Roof and floor, and Air.
  typicalBuildingGroups: {
    use: "Use", fabric: "Fabric", shading: "Summer shading", room: "Room", roof_and_floor: "Roof and floor", air: "Air",
  } as Record<string, string>,
  typicalBuildingAdvanced: "Advanced",
  typicalBuildingFields: {
    schedule: "Hours in use", t_set_heating: "Comfort band, from", t_set_cooling: "Comfort band, to", gains_w_m2: "Internal gains while in use",
    fresh_air_m3h_m2: "Fresh air while in use", heat_recovery: "Heat recovery", u_wall: "U of the walls", u_window: "U of the windows",
    g_value: "Window solar transmittance (g)", mass_capacity_kj_m2k: "Thermal capacity",
    shading_factor: "Shading factor", shading_start: "From", shading_end: "To", room: "Kind of room", height: "Storey height", depth: "Room depth",
    width: "Width, east to west", length: "Length, north to south", orientation: "Orientation", wwr: "Window share of each wall",
    roof_exposed: "Roof exposed", u_roof: "U of the roof", floor_exposed: "Floor exposed", u_floor: "U of the floor",
    ach_infiltration: "Infiltration", vent_above: "Open the windows above", vent_ach: "Maximum air through open windows",
  } as Record<string, string>,
  // The cases of use the hours come from (typical_building.SCHEDULES).
  schedules: { residential: "Residential: 6:00 to 24:00 every day", office: "Office: 8:00 to 18:00, Monday to Friday", always: "Always" } as Record<string, string>,
  scheduleWords: { residential: "Residential hours", office: "Office hours", always: "Every hour" } as Record<string, string>,
  roomKinds: { average: "Average room", box: "Box" } as Record<string, string>,
  typicalBuildingDay: "Day",
  typicalBuildingMonth: "Month",
  typicalBuildingSides: {
    ne: "North-east", se: "South-east", sw: "South-west", nw: "North-west", north: "North", east: "East", south: "South", west: "West",
  } as Record<string, string>,
  typicalBuildingSideInitials: { ne: "NE", se: "SE", sw: "SW", nw: "NW", north: "N", east: "E", south: "S", west: "W" } as Record<string, string>,
  typicalBuildingUnits: {
    metres: "m", degrees: "°", uValue: "W/m²K", celsius: "°C", wattsPerSquareMetre: "W/m²", airPerFloor: "m³/h per m²", capacity: "kJ/m²K",
    airChanges: "1/h",
  },
  typicalBuildingNotes: {
    schedule: "Internal gains and fresh air apply in these hours, infiltration in every hour.",
    comfort_band: "The room is simulated without heating or cooling. Sun is useful when the room is colder than this range and harmful " +
      "when it is warmer.",
    gains_w_m2: "People, equipment and lighting, per m² of floor.",
    fresh_air_m3h_m2: "Per m² of floor.",
    heat_recovery: "The share of the exhaust heat the ventilation recovers, 0 to 1.",
    g_value: "The whole window, frame included, 0 to 1.",
    mass_capacity_kj_m2k: "Heat stored by the walls, floors and ceilings for each degree of temperature rise, per m² of floor. " +
      "Heavier construction has a higher value.",
    shading_factor: "Share of the sun that passes the shading, from 0 to 1, for all windows. Empty: no shading.",
    shading_period: "The shading is used only between these dates. The period can cross the new year.",
    average: "A square room turned 45° with the same window share on its four walls (NE, SE, SW, NW), so all directions have the same weight. " +
      "Its side is 4 times the depth.",
    orientation: "Clockwise from north. At 0° the south wall faces south.",
    wwr: "The glazed share of each wall, 0 to 0.9.",
    roof_and_floor: "Off: no heat passes through it (adiabatic), as in a storey between two others.",
    ach_infiltration: "Outdoor air leaking in, in room volumes per hour, in every hour.",
    vent_above: "The windows open when the room is warmer than this temperature and the outdoor air is cooler.",
    vent_ach: "Maximum outdoor air through the open windows, in room volumes per hour.",
  },
  // The one line of each group of the sheet while it is closed.
  useSummary: (scheduleText: string, heatingText: string, coolingText: string, gainsText: string) =>
    `${scheduleText}, comfort ${heatingText} to ${coolingText} °C, gains ${gainsText} W/m²`,
  fabricSummary: (wallText: string, windowText: string, gText: string, capacityText: string) =>
    `U ${wallText} and ${windowText} W/m²K, g ${gText}, mass ${capacityText} kJ/m²K`,
  shadingSummary: (factorText: string, startText: string, endText: string) => `${factorText} from ${startText} to ${endText}`,
  noShading: "None",
  averageRoomSummary: (depthText: string, heightText: string, sharesText: string) => `Average, ${depthText} m deep, ${heightText} m storey; ${sharesText}`,
  boxRoomSummary: (widthText: string, lengthText: string, heightText: string, orientationText: string, sharesText: string) =>
    `Box ${widthText} × ${lengthText} × ${heightText} m, ${orientationText}° from north; ${sharesText}`,
  sameShareSummary: (shareText: string) => `windows ${shareText} on each side`,
  noWindows: "no windows",
  roofAndFloorSummary: (roofText: string | null, floorText: string | null) =>
    roofText === null && floorText === null ? "Both adiabatic"
      : roofText === null ? `Roof adiabatic, floor U ${floorText} W/m²K`
        : floorText === null ? `Roof U ${roofText} W/m²K, floor adiabatic` : `Roof U ${roofText}, floor U ${floorText} W/m²K`,
  airSummary: (infiltrationText: string, ventAboveText: string, ventAchText: string) =>
    `Infiltration ${infiltrationText} air changes per hour; windows open above ${ventAboveText} °C, up to ${ventAchText} per hour`,
  monthAbbreviations: MONTH_ABBREVIATIONS,
  calculate: "Calculate",
  calculateAgain: "Calculate again",
  calculating: "Calculating, about 10 s",
  calculationProgress: "Calculation progress",
  // Why Calculate waits: one sentence without a final period, as the run buttons' reasons.
  calculateNeedsWeatherFile: "Add a weather file in Inputs to calculate the typical building",
  calculateWaitsForValues: "Fix the values marked above to calculate",
  typicalBuildingOutOfDate: "The building or the weather file changed since this was calculated.",
  // The chart of each hour: benefit minus harm (benefit alone when the criterion does not count harm), sun-down hours gray.
  effectChartTitle: "Effect of sunlight, by hour",
  effectChartLabel: (countsHarm: boolean) =>
    "Effect of sunlight, by hour: day of the year across, hour of the day down; red where the sun warms the room below the " +
    `comfort band${countsHarm ? ", blue where it warms it above the band" : ""}, gray when the sun is down`,
  effectLegend: { heating: "useful (room too cold)", cooling: "harmful (room too warm)", none: "no effect", sunDown: "sun below the horizon" },
  weightsChartWaits: "Reading the weights",
  heatingDemand: "Heating",
  coolingDemand: "Cooling",
  demandPerYear: (valueText: string) => `${valueText} kWh/m² a year`,
  belowBand: "Below the comfort band",
  aboveBand: "Above the comfort band",
  degreeHoursPerYear: (degreeHoursText: string, hoursText: string) => `${degreeHoursText} K·h a year, in ${hoursText} hours`,
  degreeHoursNote: "Degree-hours: the degrees by which the room is outside the band in each hour, added over the year.",
  countedHours: "Hours included",
  countedHoursOfDaytime: (count: number, daytimeCount: number) => `${groupedDigits(count)} of ${groupedDigits(daytimeCount)} daytime hours`,
  countedHoursNote: "Daytime hours with a weight above 0.01.",
  // The window of the view features (view_features/): the project's features, the squares of each, and the form that fills them by numbers.
  viewFeaturesTitle: "Distant features",
  // The band of the picked features in the main 3D view (the layer "View features")
  viewFeaturesLayerNote: "The band shows the direction of each feature, not its position in the model.",
  // The sky dome and the sun path stand on the band's circle: hidden while the Distant features section of Inputs is open
  hiddenWhilePainting: "Hidden while you draw distant features",
  viewBandSquareLabel: (name: string, bearingFrom: number, bearingTo: number, altitudeFrom: number, altitudeTo: number) =>
    `${name}, bearing ${bearingFrom} to ${bearingTo}, altitude ${altitudeFrom} to ${altitudeTo}`,
  // A square of a feature of the project that the shown criterion does not tick, drawn fainter
  viewBandNotKeptLabel: (name: string) => `${name}: not used by this criterion`,
  viewBandNotBlockingLabel: (name: string) => `${name}: does not block sun and sky`,
  // After carving the band can show, per square of the run, how much of it the test points still see (the switch on its row of the
  // layers menu, the legend, the text at the pointer)
  viewBandShadingLabel: "Show on the band",
  viewBandShadings: { plain: "Features", still_seen: "View remaining" },
  viewStillSeenLegend: "View remaining",
  // Below 100 % it never reads "100 %" (99.6 would round up): a square that lost some of its view says 99 % at most.
  viewStillSeenSquareLabel: (name: string, percent: number) =>
    `${name}: ${formatPercent(percent < 100 ? Math.min(percent, 99) : percent)} of the view across the empty site remains`,
  viewStillSeenNone: "Not visible from any test point, even on an empty site",
  // The view targets of a Views criterion in the main 3D view (the layer "View targets"): outlines before a run, patches shaded by what is still seen after
  viewTargetLabel: (name: string) => `View target: ${name}`,
  viewTargetStillSeenLabel: (percent: number) => `${formatPercent(percent < 100 ? Math.min(percent, 99) : percent)} of the view across the empty site remains here`,
  viewTargetNotSeen: "Not visible from any test point, even on an empty site",
  viewTargetShadings: { plain: "Targets", still_seen: "View remaining" },
  viewFeatureListLabel: "Features",
  addViewFeature: "Add feature",
  viewFeatureRowLabel: (name: string, squares: number, blocks = false) =>
    `${name}, ${squares} ${squares === 1 ? "square" : "squares"}${blocks ? ", blocks sun and sky" : ""}`,
  viewFeatureSquareCount: (squares: number) => `${squares} ${squares === 1 ? "square" : "squares"}`,
  viewFeatureName: "Name",
  viewFeatureColor: "Color",
  viewFeatureActions: (name: string) => `Actions for ${name}`,
  renameViewFeature: "Rename",
  renameViewFeatureTitle: (name: string) => `Rename ${name}`,
  deleteViewFeatureItem: "Delete",
  viewFeatureFieldLabel: (field: string, featureName: string) => `${field} of ${featureName}`,
  viewFeatureNameTaken: "Another feature has this name",
  viewFeatureNameEmpty: "A feature needs a name",
  viewFeatureNotNumber: "Enter a number",
  viewFeatureNoSquares: "No squares yet",
  viewFeatureExtent: (bearingFrom: number, bearingTo: number, altitudeFrom: number, altitudeTo: number) =>
    `Bearings ${bearingFrom}° to ${bearingTo}°, altitudes ${altitudeFrom}° to ${altitudeTo}°`,
  viewFeatureUsedBy: (criteria: string) => `Used by ${criteria}`,
  blocksSunAndSky: "Blocks sun and sky",
  blocksSunAndSkyHint: "For a distant mountain or tower that shades the site. It does not affect Views criteria.",
  obstacleBelowHorizon: "It is below the horizon and blocks nothing.",
  obstacleOnlyLow: (top: number) => `It is only ${top}° high and blocks little sun.`,
  viewFeatureUsedByNone: "Not used by a criterion yet",
  deleteViewFeature: "Delete feature",
  deleteViewFeatureTitle: "Delete this feature?",
  deleteViewFeatureExplanation: (name: string, criteria: string | null, squares: number) => {
    const lost = `${squares} ${squares === 1 ? "square" : "squares"}`;
    if (criteria === null) return `${name} and its ${lost} will be deleted. This cannot be undone.`;
    return `${name} is used by ${criteria}. Deleting it also removes it from ${criteria}. This cannot be undone.`;
  },
  viewFeaturesByNumbers: "Numbers",
  viewFeaturesByNumbersHelp: "Each square is 2° wide and 2° high. Values are rounded outward to whole squares. Bearings are measured clockwise from true north.",
  byNumbersFrom: "From (bearing, °)",
  byNumbersTo: "To (bearing, °)",
  byNumbersBottom: "Bottom (altitude, °)",
  byNumbersTop: "Top (altitude, °)",
  byNumbersBearing: "Bearing",
  byNumbersAltitude: "Altitude",
  byNumbersRangeTo: "to",
  byNumbersField: (field: string, featureName: string) => `${field} for ${featureName}`,
  byNumbersFill: "Fill",
  byNumbersClear: "Clear",
  byNumbersFillTitle: "Assign the free squares in this rectangle to the selected feature",
  byNumbersClearTitle: "Remove the squares in this rectangle from the selected feature",
  viewFeaturesNotLoaded: "The distant features could not be loaded.",
  viewFeaturesTryAgain: "Try again",
  // The window's 3D view (view_features/ViewFeaturesViewport.tsx)
  viewFeaturesSkylineNote: "The gray area on the band shows the surroundings as seen from the middle of the site. The analysis uses every test point.",
  viewFeaturesEyeInBuilding: "This eye height is inside a building. Change it to see the surroundings.",
  viewFeaturesNeedMaxVolume: "Add a maximum volume to see the band.",
  viewFeaturesEyeHeight: "Eye height",
  viewFeaturesEyeHeightHelp: "Height of the band above the base of the maximum volume. It changes only the drawing, not the analysis. " +
    "Empty: the middle height of the test surfaces, or just above the building if the middle of the site is inside one.",
  viewFeaturesEyeHeightOutOfRange: (top: string) => `Enter a height from 0 to ${top} m`,
  // The line under the window's view while the pointer is over the band
  viewFeaturesUnderPointer: (bearingFrom: number, bearingTo: number, altitudeFrom: number, altitudeTo: number, featureName: string | null) =>
    `Bearing ${bearingFrom} to ${bearingTo}, altitude ${altitudeFrom} to ${altitudeTo}${featureName === null ? "" : `: ${featureName}`}.`,
  viewFeaturesMeetsGround: (distance: string) => `A sight line here meets the ground ${distance} away.`,
  // After the toggle "Include below the horizon" is turned off (*owners*: the names of the features that had squares below it, listed)
  viewFeaturesTookBelowHorizon: (squares: number, owners: string) =>
    `${squares === 1 ? "1 square" : `${squares} squares`} below the horizon ${squares === 1 ? "was" : "were"} removed from ${owners}. Use Undo to restore ${squares === 1 ? "it" : "them"}.`,
  // After a Fill by numbers while the toggle is off
  viewFeaturesFillLeftBelowHorizon: "Squares below the horizon were not filled. Turn on Include below the horizon to fill them.",
  // After a stroke or a Fill that passed over squares of other features (*names*: those features)
  viewFeaturesLeftAsTheyAre: (squares: number, names: readonly string[]) => {
    const counted = squares === 1 ? "1 square belongs" : `${squares} squares belong`;
    const owner = names.length === 1 ? names[0] : "other features";
    return `${counted} to ${owner} and did not change.`;
  },
  // The drawing bar over the main view (view_features/DrawingBar.tsx)
  paintTools: {
    label: "Draw distant features",
    tools: "Tools",
    look: "Look around",
    lookHelp: "Turn the view with the left button, move it with the right, zoom with the wheel",
    paint: "Paint",
    paintHelp: "Click or drag on the band to assign free squares to the selected feature. Squares of other features do not change. The right button turns the view and the middle one moves it. Esc cancels the stroke.",
    erase: "Erase",
    eraseHelp: "Click or drag on the band to remove squares from the selected feature. The right button turns the view and the middle one moves it. Esc cancels the stroke.",
    box: "Box",
    boxHelp: "Drag a rectangle on the band to assign its free squares to the selected feature. Hold Alt when you release the button to remove them instead.",
    numbers: "Numbers",
    numbersHelp: "Type the bearings and altitudes of a rectangle to fill or clear it",
    undo: "Undo",
    undoHelp: "Undo the last stroke, Fill or Clear (Ctrl+Z)",
    redo: "Redo",
    redoHelp: "Redo what was undone (Ctrl+Y)",
    belowHorizon: "Include below the horizon",
    belowHorizonHelp: "On: the band extends to 30° below the horizon, for features lower than the site, such as the sea seen from a hill. " +
      "Off: the band starts at the horizon. Turning it off removes the squares below the horizon from every feature. Use Undo to restore them.",
    needFeature: "Add a feature to paint",
    fade: "Fade context",
    fadeHelp: "Makes the context and the terrain transparent, to show the band behind them",
  },
  // The tick list of a Views criterion (criteria/ViewFeaturePicks.tsx)
  viewFeaturePicks: {
    heading: "Features to keep in view",
    none: "No distant features yet.",
    draw: "Draw in Inputs",
    edit: "Edit in Inputs",
    nothingPainted: "not drawn yet",
    needsPainted: "Select at least one feature that is drawn on the band.",
    tickLabel: (name: string) => `Keep ${name} in view`,
  },
  // What a Views criterion looks at, and the tick list of its view targets (criteria/ViewTargetPicks.tsx)
  viewLookAt: { heading: "View of", features: "Distant features", targets: "View targets" },
  viewTargetPicks: {
    hint: "Add a set under Test surfaces with Import, Pick or Draw.",
    needsPick: "Select at least one view target.",
    tickLabel: (name: string) => `Keep ${name} in view`,
    usedAsTestSurface: "Used as a test surface of this criterion",
    usedAsTarget: "Used as a view target of this criterion",
  },
  // Removing a surface set that criteria pick as a view target (common/SurfaceSetsBox.tsx)
  removeTargetSet: {
    title: "Remove this surface set?",
    explanation: (setName: string, criteria: string) => `${setName} is a view target of ${criteria}. Removing it also removes it from ${criteria}.`,
    confirm: "Remove",
  },
  // A run stopped because the squares of a feature hold no direction cell at the size the run cuts the view into.
  viewFeatureTooSmall: (name: string) =>
    `The feature ${name} is too small for this run. Paint more squares for it.`,
};
