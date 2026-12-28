// The results of the Develop workspace, from the development block of the massing's plates.json: a
// FAR meter (the buildable form, the floors received, the extra, the cut and what not even the maximum volume holds, against the
// floor area FAR permits; the limit that binds) and one table: what the
// rules permit, what the envelope holds alone and within the rules, the buildable form, the extra the envelope still holds within the
// rules, the floors received from other sites and the floors the envelope cuts (the view's colours), each as floor area,
// footprint, storeys and height where they apply; each floor area in the unit the viewer chose (a share of what FAR permits,
// FAR, or m2). Then, where the massing gives them: a row per site with the block's totals and
// the balance of the short sites against the extra of the others; the five steps from vertical to spread compared; each storey's floor
// area. The view draws the meter, the balance, the steps and the storeys as bars from these numbers. "–": not set.
import { formatNumber, formattedNumber } from "../format_numbers";
import { messages } from "../messages";
import { rulesScope, sharedRulesOf, type SiteRulesByName } from "./rules_scope";

export interface EnvelopeCut {
  /** The floors this form needs beyond the envelope to reach FAR, within coverage, the height limit and the maximum volume. */
  floor_area_m2: number;
  /** What FAR permits that does not fit even then. */
  still_short_m2: number;
}

/** What the envelope holds within the rules: the form and the extra it could still take. */
export interface WithinRules {
  floor_area_m2: number;
  footprint_m2: number;
  storeys: number;
  height_m: number;
}

/** One of the five steps from vertical to spread development, with the same rules. */
export interface AllocationStep {
  allocation: number;
  floor_area_m2: number;
  footprint_m2: number;
  storeys: number;
  height_m: number;
  /** What the step misses of FAR (m2); null without a FAR. */
  short_m2: number | null;
  cut_m2: number;
  /** With the rules over all sites as one plot, the sites this step leaves without a floor; null with rules per site. */
  empty_sites?: string[] | null;
}

export interface StoreyFigures {
  storey: number;
  bottom_m: number;
  top_m: number;
  floor_m2: number;
  extra_m2: number;
  cut_m2: number;
  received_m2: number;
}

export interface Transfer {
  short_m2: number;
  received_m2: number;
  still_short_m2: number;
}

export interface Development {
  plot_area: number | null;
  max_volume_footprint_m2: number;
  floor_area_target: number | null;
  footprint_cap: number | null;
  capacity_m2: number;
  capacity_footprint_m2: number;
  capacity_storeys: number;
  footprint_m2: number;
  storeys: number;
  height_m: number;
  module_m: number;
  binding: "far" | "coverage" | "height_limit" | "envelope" | null;
  /** When this form is short of FAR: the floors it needs beyond the envelope (outside.obj draws them). */
  envelope_cut?: EnvelopeCut | null;
  /** The floor area this form could still take in the envelope within coverage and the height limit (room.obj draws it). */
  room_floor_area_m2?: number;
  within_rules?: WithinRules;
  by_allocation?: AllocationStep[] | null;
  /** With the rules over two sites or more as one plot, the sites the form leaves without a floor although the envelope holds
   *  some there (the other sites took up the coverage or FAR first); null with rules per site or fewer than two sites. */
  empty_sites?: string[] | null;
  per_storey?: StoreyFigures[];
  /** How long the build took (s). */
  build_seconds?: number;
  /** With rules per site and the transfer on: what the short sites miss and what the others received (received.obj draws it). */
  transfer?: Transfer | null;
  /** With rules per site, each site's figures (the totals above add them up); null or absent with one plot. */
  sites?: DevelopmentOfSite[] | null;
}

export interface DevelopmentOfSite {
  name: string;
  plot_area: number;
  floor_area_target: number | null;
  footprint_cap: number | null;
  floor_area_m2: number;
  binding: Development["binding"];
  envelope_cut: EnvelopeCut | null;
  room_floor_area_m2?: number;
  /** With the transfer on: the floor area this site received from the short sites. */
  received_m2?: number;
}

/** How Develop gives a floor area: a share of the floor area FAR permits, a ratio to the plot (FAR), or square metres. */
export type DevelopUnit = "share" | "far" | "m2";
export const DEVELOP_UNITS: readonly DevelopUnit[] = ["share", "far", "m2"];

export interface DevelopFiguresOptions {
  /** The floor area of the plates built (plates.json total_floor_area_m2). */
  reached: number;
  /** The height limit all sites share; null without one, or when each site has rules of its own. */
  heightLimit: number | null;
  /** The project has a terrain. */
  terrain: boolean;
  /** The step from vertical to spread the massing was built with (0 to 1), to mark it among the five; null when not known. */
  allocation?: number | null;
  /** The unit the viewer chose; m2 when absent. A unit whose reference is missing (no FAR, no plot area) falls back to m2. */
  unit?: DevelopUnit;
}

/** A row of the results table; the rows of the view's colours carry their swatch. */
export type RowKind = "rules" | "envelope" | "within" | "form" | "room" | "received" | "outside" | "beyond";

export interface DevelopRow {
  kind: RowKind;
  label: string;
  /** The floor area in the unit shown. */
  floorArea: string;
  /** The floor area in every unit there is ("22 538 m², FAR 3.23, 95 % of FAR"), for its tooltip. */
  floorTitle?: string;
  footprint: string;
  /** The footprint's share of the plot ("60 %", the column says of the plot), under the footprint; absent when there is none. */
  footprintShare?: string;
  storeys: string;
  height: string;
}

export interface SiteRow {
  name: string;
  /** The floor area FAR permits the site in m2, or its FAR in the other units. */
  permits: string;
  reached: string;
  cut: string;
  extra: string;
  received: string;
  limit: string;
  short: boolean;
}

export interface StepRow {
  name: string;
  /** Its index among the five, 0 the most vertical. */
  index: number;
  /** Its value of vertical vs spread, which building it sets. */
  allocation: number;
  /** Its floor area in the unit shown. */
  buildable: string;
  /** What it misses of FAR in the unit shown ("0" within a module, "–" without a FAR). */
  short: string;
  storeys: string;
  /** Its footprint as its share of the plot ("45 %"), or in m2 without a plot area (coverage false). */
  footprint: string;
  coverage: boolean;
  floorM2: number;
  footprintM2: number;
  heightM: number;
  storeyCount: number;
  /** What it misses of FAR (0 within a module); null without a FAR. */
  shortM2: number | null;
  /** The step the massing was built with. */
  current: boolean;
  /** The step that misses the least of FAR (the first of equals, or the step built within a module of it); none when the steps
   *  miss the same within a module. */
  least: boolean;
}

export interface StoreyRow {
  /** The storey's number, 1 the ground floor. */
  number: number;
  label: string;
  bottom: string;
  /** The form's floor area on it in the unit shown. */
  floor: string;
  floorM2: number;
  extraM2: number;
  cutM2: number;
  receivedM2: number;
}

/** The floor area FAR permits and what fills it (m2), for the FAR meter, and its figures in the unit shown. */
export interface FarMeter {
  permitted: number;
  buildable: number;
  received: number;
  extra: number;
  /** What is still missing and the envelope cuts (after a transfer, what was not received). */
  cut: number;
  /** What not even the maximum volume holds. */
  beyond: number;
  /** What the form misses beyond a module; 0 when FAR is met. */
  short: number;
  /** The buildable floor area ("77 %", "FAR 2.65", "18 482"), against what ("of permitted", "of 3.42 permitted", "of 23 843 m²
   *  permitted"), then "FAR met" or, while the form is under FAR, the limit that keeps it there ("Limited by coverage"; null
   *  when no limit binds). How much is missing the figures already say, and the bar and the Cut row. */
  figures: { built: string; of: string; status: string | null };
}

/** With rules per site: what the short sites miss, the extra of the others, what a transfer moved (null without one), all in m2, and
 *  the floor area FAR permits the block (null unless every site has a FAR), for their shares. */
export interface SiteBalance {
  short: number;
  extra: number;
  transferable: number;
  received: number | null;
  permitted: number | null;
}

export interface DevelopReport {
  /** The unit the figures are in (the one chosen, or m2 when its reference is missing), and the units the viewer can choose. */
  unit: DevelopUnit;
  units: DevelopUnit[];
  /** The FAR meter; null without a FAR. */
  meter: FarMeter | null;
  /** The limit that binds ("coverage"); null when none does. */
  limit: string | null;
  rows: DevelopRow[];
  /** With rules per site: a row per site, the block's totals, and the balance (null when no site is short). */
  sites: { rows: SiteRow[]; total: SiteRow; transfer: boolean; balance: SiteBalance | null } | null;
  /** The five steps from vertical to spread development with the same rules; null when the massing has no rules. */
  steps: StepRow[] | null;
  /** Each storey with floor area; whether one has extra, cut or received floors. */
  storeys: { rows: StoreyRow[]; extra: boolean; cut: boolean; received: boolean } | null;
  notes: string[];
}

const NONE = "–";
/** A shortfall under this share of what FAR permits counts as FAR met. */
const NEGLIGIBLE_SHARE = 0.005;
const number = (value: number | null | undefined) => (value === null || value === undefined ? NONE : formatNumber(value));
const ratio = (value: number) => formattedNumber(Math.round(100 * value) / 100);              // FAR to two decimals

/** How floor areas read in *unit* against *permitted* (the floor area FAR permits) and *plot*: the unit used (m2 when the chosen
 *  one has no reference), a floor area in it, and one in every unit there is. *marked*: a floor area that falls back to m2 says so
 *  ("1 535 m²"), for a column whose other cells are in the chosen unit. */
export function floorAreaUnit(unit: DevelopUnit, permitted: number | null, plot: number | null, marked = false) {
  const used: DevelopUnit = unit === "share" && permitted !== null && permitted > 0 ? "share" : unit === "far" && plot !== null && plot > 0 ? "far" : "m2";
  // A floor area under half a percent of FAR reads "<1 %", not "0 %"; the % after a no-break space, so it never wraps alone
  const share = (value: number) => (value > 0 && 100 * value / permitted! < 0.5 ? "<1 %" : `${formatNumber(100 * value / permitted!)} %`);
  // A floor area under half a hundredth of the plot reads "<0.01", not "0"
  const far = (value: number) => (value > 0 && value / plot! < 0.005 ? "<0.01" : ratio(value / plot!));
  const inUnit = (value: number, shown: DevelopUnit) =>
    shown === "share" ? share(value) : shown === "far" ? far(value) : formatNumber(value);
  return {
    used,
    text: (value: number) => (marked && used !== unit ? formatNumber(value, messages.units.squareMetres) : inUnit(value, used)),
    all: (value: number) => [formatNumber(value, messages.units.squareMetres),
                             ...(plot !== null && plot > 0 ? [messages.developTable.farShare(inUnit(value, "far"))] : []),
                             ...(permitted !== null && permitted > 0 ? [messages.developOfFar(inUnit(value, "share"))] : [])].join(", "),
  };
}

export function developReport(development: Development, options: DevelopFiguresOptions): DevelopReport {
  const { plot_area: plot, floor_area_target: target, footprint_cap: cap, binding } = development;
  const fmt = floorAreaUnit(options.unit ?? "m2", target, plot);
  const units = DEVELOP_UNITS.filter((unit) => floorAreaUnit(unit, target, plot).used === unit);
  // Trimming lands on whole modules, so a form within one module's floor area of the target reaches it.
  const module = development.module_m ** 2;
  // With rules per site, what the sites short by more than a module miss (each site lands on whole modules of its own)
  const sites = development.sites ?? null;
  const transferred = development.transfer ?? null;
  const received = transferred?.received_m2 ?? 0;
  // With a transfer, what is still short once the sites with extra took their part
  const missing = target === null ? 0 : sites === null ? target - options.reached
    : transferred !== null ? transferred.still_short_m2 : sites.reduce((sum, site) => sum + Math.max(0, siteShort(site, module)), 0);
  const short = target !== null && (sites === null ? shortOf(target, options.reached, module) > 0
    : shortOf(target, target - missing, module) > 0);
  const limit = binding === null ? null : messages.developLimitNames[binding];
  const envelopeCut = development.envelope_cut ?? null;
  const beyond = envelopeCut !== null && envelopeCut.still_short_m2 > module ? envelopeCut.still_short_m2 : 0;
  const meter: FarMeter | null = target === null ? null : {
    permitted: target, buildable: options.reached, received, extra: development.room_floor_area_m2 ?? 0,
    cut: short ? Math.max(0, missing - beyond) : 0, beyond: short ? beyond : 0,
    short: short ? missing : 0,
    figures: {
      built: fmt.used === "far" ? messages.developMeterBuiltFar(fmt.text(options.reached)) : fmt.text(options.reached),
      of: fmt.used === "share" ? messages.developMeterOf.share : fmt.used === "far" ? messages.developMeterOf.far(ratio(target / plot!))
        : messages.developMeterOf.m2(formatNumber(target, messages.units.squareMetres)),
      status: !short ? messages.developFarMet : binding === null ? null : messages.developLimitedBy(messages.developLimitPhrases[binding]),
    },
  };

  const labels = messages.developTable;
  const coverage = (footprint: number) => (plot === null ? undefined : labels.plotShare(formatNumber(100 * footprint / plot)));
  const floor = (value: number | null | undefined) =>
    value === null || value === undefined ? { floorArea: NONE } : { floorArea: fmt.text(value), floorTitle: fmt.all(value) };
  const hasRules = target !== null || cap !== null || options.heightLimit !== null;
  const rows: DevelopRow[] = [];
  if (hasRules) {
    rows.push({ kind: "rules", label: labels.rules, ...floor(target), footprint: number(cap),
                footprintShare: cap === null ? undefined : coverage(cap), storeys: NONE, height: number(options.heightLimit) });
  }
  rows.push({ kind: "envelope", label: hasRules ? labels.envelope : labels.envelopeOnly, ...floor(development.capacity_m2),
              footprint: number(development.capacity_footprint_m2), storeys: number(development.capacity_storeys), height: NONE });
  const within = development.within_rules;
  if (hasRules && within !== undefined) {
    rows.push({ kind: "within", label: labels.within, ...floor(within.floor_area_m2), footprint: number(within.footprint_m2),
                footprintShare: coverage(within.footprint_m2), storeys: number(within.storeys), height: number(within.height_m) });
  }
  rows.push({ kind: "form", label: labels.form, ...floor(options.reached), footprint: number(development.footprint_m2),
              footprintShare: coverage(development.footprint_m2), storeys: number(development.storeys), height: number(development.height_m) });
  // With a FAR the meter's bar gives the extra, the floors received, the cut and what not even the maximum volume holds (each part
  // names its floor area); the table gives them only without one.
  const room = development.room_floor_area_m2 ?? 0;
  if (meter === null && (cap !== null || room > 0)) {
    rows.push({ kind: "room", label: labels.room, ...floor(room), footprint: "", storeys: "", height: "" });
  }
  if (meter === null && transferred !== null && transferred.received_m2 > 0) {
    rows.push({ kind: "received", label: labels.received, ...floor(transferred.received_m2), footprint: "", storeys: "", height: "" });
  }
  if (meter === null && envelopeCut !== null && envelopeCut.floor_area_m2 > 0) {
    rows.push({ kind: "outside", label: labels.outside, ...floor(envelopeCut.floor_area_m2), footprint: "", storeys: "", height: "" });
    if (envelopeCut.still_short_m2 > module) {
      rows.push({ kind: "beyond", label: labels.beyond, ...floor(envelopeCut.still_short_m2), footprint: "", storeys: "", height: "" });
    }
  }
  // The site area the shares of the footprint are read against, and whether it is the maximum volume's footprint (no site area set)
  const isFootprint = plot !== null && Math.abs(plot - development.max_volume_footprint_m2) < 1e-6;
  const siteArea = plot === null ? [] : [messages.developSiteArea(formatNumber(plot, messages.units.squareMetres), isFootprint)];
  const notes = [...siteArea, ...(options.terrain ? [messages.developSlopedGround] : [])];
  const unit = options.unit ?? "m2";
  return { unit: fmt.used, units, meter, limit, rows, sites: sitesOf(development, module, unit), steps: stepsOf(development, options, fmt),
           storeys: storeysOf(development, fmt), notes };
}

/** What a site misses of its FAR, or 0 within one module's floor area of it (or without a FAR). */
/** What a plot misses of *target* when it counts as short: more than one module's floor area (trimming lands on whole modules) and
 *  at least half a percent of the target (less reads as 100 %); else 0. */
function shortOf(target: number, reached: number, module: number): number {
  const missing = target - reached;
  return missing <= module || missing < NEGLIGIBLE_SHARE * target ? 0 : missing;
}

function siteShort(site: DevelopmentOfSite, module: number): number {
  return site.floor_area_target === null ? 0 : shortOf(site.floor_area_target, site.floor_area_m2, module);
}

function sitesOf(development: Development, module: number, unit: DevelopUnit): DevelopReport["sites"] {
  const sites = development.sites ?? null;
  if (sites === null) return null;
  const transfer = development.transfer ?? null;
  const shortOfSite = (site: DevelopmentOfSite) => siteShort(site, module);
  const blankIfNone = (text: (value: number) => string, value: number | undefined) => (value === undefined || value <= 0 ? "" : text(value));
  // Each site against its own FAR and plot; m2 says so where a site has no FAR to read a share against
  const permitsOf = (target: number | null, plot: number) =>
    target === null ? messages.developNoFar : unit === "m2" ? formatNumber(target) : ratio(target / plot);
  const rows = sites.map((site): SiteRow => {
    const { text } = floorAreaUnit(unit, site.floor_area_target, site.plot_area, true);
    return {
      name: site.name,
      permits: permitsOf(site.floor_area_target, site.plot_area),
      reached: text(site.floor_area_m2),
      cut: blankIfNone(text, site.envelope_cut?.floor_area_m2),        // a shortfall with nothing cut has a cut of 0
      extra: blankIfNone(text, site.room_floor_area_m2),
      received: blankIfNone(text, site.received_m2),
      limit: site.binding === null ? "" : messages.developLimitNames[site.binding],
      short: shortOfSite(site) > 0,
    };
  });
  const sum = (values: (number | undefined)[]) => values.reduce<number>((total, value) => total + (value ?? 0), 0);
  const targets = sites.map((site) => site.floor_area_target);
  const blockTarget = targets.some((value) => value === null) ? null : sum(targets.map((value) => value ?? 0));
  const blockPlot = sum(sites.map((site) => site.plot_area));
  const { text } = floorAreaUnit(unit, blockTarget, blockPlot, true);
  const total: SiteRow = {
    name: messages.developAllSites,
    permits: targets.every((value) => value === null) ? messages.developNoFar
      : unit === "m2" ? formatNumber(sum(targets.map((value) => value ?? 0)))
        // A FAR on some sites only: no FAR of the block to read; the floor area those sites permit, with its unit under a FAR header
        : blockTarget === null ? formatNumber(sum(targets.map((value) => value ?? 0)), messages.units.squareMetres) : ratio(blockTarget / blockPlot),
    reached: text(sum(sites.map((site) => site.floor_area_m2))),
    cut: blankIfNone(text, sum(sites.map((site) => site.envelope_cut?.floor_area_m2))),
    extra: blankIfNone(text, sum(sites.map((site) => site.room_floor_area_m2))),
    received: blankIfNone(text, sum(sites.map((site) => site.received_m2))),
    limit: "", short: false,
  };
  // What the short sites miss against the extra of the sites that are not short: the floor area a transfer could move
  const missing = sum(sites.map(shortOfSite));
  const extra = sum(sites.filter((site) => shortOfSite(site) === 0).map((site) => site.room_floor_area_m2));
  const short = transfer !== null ? transfer.short_m2 : missing;
  const balance: SiteBalance | null = short <= 0 ? null : {
    short, extra: transfer !== null ? extra + transfer.received_m2 : extra,          // the extra before the transfer took from it
    transferable: Math.min(short, transfer !== null ? extra + transfer.received_m2 : extra),
    received: transfer === null ? null : transfer.received_m2,
    permitted: blockTarget,
  };
  return { rows, total, transfer: transfer !== null, balance };
}

function stepsOf(development: Development, options: DevelopFiguresOptions, fmt: ReturnType<typeof floorAreaUnit>): StepRow[] | null {
  const steps = development.by_allocation ?? null;
  if (steps === null || steps.length === 0) return null;
  const allocation = options.allocation ?? null;
  const current = allocation === null ? -1
    : steps.reduce((best, step, index) => (Math.abs(step.allocation - allocation) < Math.abs(steps[best].allocation - allocation) ? index : best), 0);
  // The least short only when the steps differ by more than a module (when coverage or the envelope binds, every step builds the
  // same); the step built when it is within a module of the least
  const module = development.module_m ** 2;
  const shorts = steps.map((step) => step.short_m2);
  const known = shorts.filter((value): value is number => value !== null);
  const smallest = shorts.reduce<number>((best, value, index) => ((value ?? Infinity) < (shorts[best] ?? Infinity) - 1e-6 ? index : best), 0);
  const builtShort = current < 0 ? null : shorts[current];
  const least = known.length === 0 || Math.max(...known) - Math.min(...known) <= module ? -1
    : builtShort !== null && builtShort - (shorts[smallest] ?? 0) <= module ? current : smallest;
  const plot = development.plot_area;
  const coverage = plot !== null && plot > 0;
  // A step short by a module or less, or by under half a percent of FAR, meets it
  const target = development.floor_area_target;
  const stepShort = (short: number) => (target === null ? 0 : shortOf(target, target - short, module));
  return steps.map((step, index) => ({
    name: messages.shapeStepShortNames[index] ?? formattedNumber(step.allocation),
    index,
    allocation: step.allocation,
    floorM2: step.floor_area_m2,
    footprintM2: step.footprint_m2,
    heightM: step.height_m,
    storeyCount: step.storeys,
    shortM2: step.short_m2 === null ? null : stepShort(step.short_m2),
    buildable: fmt.text(step.floor_area_m2),
    short: step.short_m2 === null ? NONE : step.short_m2 < 0.5 ? "0" : fmt.text(step.short_m2),
    storeys: number(step.storeys),
    footprint: coverage ? messages.developTable.plotShare(formatNumber(100 * step.footprint_m2 / plot)) : formatNumber(step.footprint_m2),
    coverage,
    current: index === current,
    least: index === least,
  }));
}

function storeysOf(development: Development, fmt: ReturnType<typeof floorAreaUnit>): DevelopReport["storeys"] {
  const storeys = development.per_storey ?? [];
  if (storeys.length === 0) return null;
  const metres = (value: number) => formattedNumber(Math.round(value * 10) / 10);
  return {
    rows: storeys.map((row) => ({ number: row.storey + 1, label: messages.storeyRowLabel(row.storey + 1), bottom: metres(row.bottom_m),
                                  floor: row.floor_m2 > 0 ? fmt.text(row.floor_m2) : "",
                                  floorM2: row.floor_m2, extraM2: row.extra_m2, cutM2: row.cut_m2, receivedM2: row.received_m2 })),
    extra: storeys.some((row) => row.extra_m2 > 0),
    cut: storeys.some((row) => row.cut_m2 > 0),
    received: storeys.some((row) => row.received_m2 > 0),
  };
}

/** When the rules over all sites as one plot leave a site without a floor: which sites, and what to change. Rules per site,
 *  or the step of vertical vs spread nearest the current one that leaves no site empty (none when every step does). */
export function emptySitesNote(development: Development, allocation: number | null): string | null {
  const names = development.empty_sites ?? [];
  if (names.length === 0) return null;
  const steps = development.by_allocation ?? [];
  const fits = steps.map((step, index) => ({ step, index })).filter(({ step }) => step.empty_sites != null && step.empty_sites.length === 0);
  const nearest = allocation === null || fits.length === 0 ? fits[0]
    : fits.reduce((best, fit) => (Math.abs(fit.step.allocation - allocation) < Math.abs(best.step.allocation - allocation) ? fit : best));
  const taken = development.binding === null ? null : messages.developTakenUp[development.binding] ?? null;
  const sites = names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
  return messages.developEmptySites(sites, names.length, taken, nearest === undefined ? null : messages.shapeStepShortNames[nearest.index]);
}

/** The figures Develop shows, from the settings as it shows them (*shown*: a setting's value by name), its plates file, whether the
 *  project has drawn sites and terrain, and the floor area unit; null without a massing or without its development figures. The Develop
 *  panel and the project report read them from here. */
export function developReportOfSettings(shown: (name: string) => unknown, platesFile: { total_floor_area_m2: number; development?: Development } | null,
                                        hasSites: boolean, terrain: boolean, unit: DevelopUnit): DevelopReport | null {
  const development = platesFile?.development;
  if (platesFile === null || development === undefined) return null;
  const numberOrNull = (name: string) => { const value = shown(name); return typeof value === "number" ? value : null; };
  const siteRules = (shown("site_rules") as SiteRulesByName | null | undefined) ?? null;
  const ownRules = rulesScope(hasSites && shown("rules_per_site") === true, siteRules, sharedRulesOf(shown)) === "own";
  return developReport(development, { reached: platesFile.total_floor_area_m2, heightLimit: ownRules ? null : numberOrNull("height_limit"),
                                      terrain, allocation: numberOrNull("allocation"), unit });
}
