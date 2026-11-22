// The results of the Develop workspace (design/develop-workspace.md), from the development block of the massing's plates.json: a
// FAR meter (the buildable form, the floors received, the extra, the cut and what not even the maximum volume holds, against the
// floor area FAR permits; the limit that binds) and one table: what the
// rules permit, what the envelope holds alone and within the rules, the buildable form, the extra the envelope still holds within the
// rules, the floors received from other sites and the floors the envelope cuts (the view's colours), each as floor area (with its
// FAR), footprint, storeys and height where they apply. Then, where the massing gives them: a row per site with the block's totals and
// the balance of the short sites against the extra of the others; the five steps of height or spread compared; each storey's floor
// area. The view draws the meter, the balance, the steps and the storeys as bars from these numbers. "–": not set.
import { formatNumber, formattedNumber } from "../format_numbers";
import { messages } from "../messages";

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

/** One of the five steps of height or spread, with the same rules. */
export interface AllocationStep {
  allocation: number;
  floor_area_m2: number;
  footprint_m2: number;
  storeys: number;
  height_m: number;
  /** What the step misses of FAR (m2); null without a FAR. */
  short_m2: number | null;
  cut_m2: number;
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

export interface DevelopFiguresOptions {
  /** The floor area of the plates built (plates.json total_floor_area_m2). */
  reached: number;
  /** The height limit of the rules (one plot); null without one, or with rules per site. */
  heightLimit: number | null;
  /** The project has a terrain. */
  terrain: boolean;
  /** The step of height or spread the massing was built with (0 to 1), to mark it among the five; null when not known. */
  allocation?: number | null;
}

/** A row of the results table; the rows of the view's colours carry their swatch. */
export type RowKind = "rules" | "envelope" | "within" | "form" | "room" | "received" | "outside" | "beyond";

export interface DevelopRow {
  kind: RowKind;
  label: string;
  floorArea: string;
  /** The floor area as FAR of the plot ("FAR 1.75"), under the floor area; absent without a plot area. */
  floorShare?: string;
  footprint: string;
  /** The footprint's share of the plot ("60 %", the column says of the plot), under the footprint; absent when there is none. */
  footprintShare?: string;
  storeys: string;
  height: string;
}

export interface SiteRow {
  name: string;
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
  /** Its index among the five (its silhouette). */
  index: number;
  buildable: string;
  short: string;
  cut: string;
  storeys: string;
  floorM2: number;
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
  floor: string;
  extra: string;
  cut: string;
  received: string;
  floorM2: number;
  extraM2: number;
  cutM2: number;
  receivedM2: number;
}

/** The floor area FAR permits and what fills it (m2), for the FAR meter. */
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
  /** The share of the permitted floor area missed ("30"); null when FAR is met. */
  shortShare: string | null;
}

/** With rules per site: what the short sites miss, the extra of the others, and what a transfer moved (null without one). */
export interface SiteBalance {
  short: number;
  extra: number;
  transferable: number;
  received: number | null;
}

export interface DevelopReport {
  /** The FAR meter; null without a FAR. */
  meter: FarMeter | null;
  /** The limit that binds ("coverage"); null when none does. */
  limit: string | null;
  rows: DevelopRow[];
  /** With rules per site: a row per site, the block's totals, and the balance (null when no site is short). */
  sites: { rows: SiteRow[]; total: SiteRow; transfer: boolean; balance: SiteBalance | null } | null;
  /** The five steps of height or spread with the same rules; null when the massing has no rules. */
  steps: StepRow[] | null;
  /** Each storey with floor area; the columns of the extra, the cut and the received only when one has some. */
  storeys: { rows: StoreyRow[]; extra: boolean; cut: boolean; received: boolean } | null;
  notes: string[];
}

const NONE = "–";
const number = (value: number | null | undefined) => (value === null || value === undefined ? NONE : formatNumber(value));
const blankIfNone = (value: number | undefined) => (value === undefined || value <= 0 ? "" : formatNumber(value));

export function developReport(development: Development, options: DevelopFiguresOptions): DevelopReport {
  const { plot_area: plot, floor_area_target: target, footprint_cap: cap, binding } = development;
  // Trimming lands on whole modules, so a form within one module's floor area of the target reaches it.
  const module = development.module_m ** 2;
  // With rules per site, what the sites short by more than a module miss (each site lands on whole modules of its own)
  const sites = development.sites ?? null;
  const missing = target === null ? 0 : sites === null ? target - options.reached
    : sites.reduce((sum, site) => sum + Math.max(0, siteShort(site, module)), 0);
  const short = target !== null && missing > module;
  const limit = binding === null ? null : messages.developLimitNames[binding];
  const transferred = development.transfer ?? null;
  const received = transferred?.received_m2 ?? 0;
  const envelopeCut = development.envelope_cut ?? null;
  const beyond = envelopeCut !== null && envelopeCut.still_short_m2 > module ? envelopeCut.still_short_m2 : 0;
  const meter: FarMeter | null = target === null ? null : {
    permitted: target, buildable: options.reached, received, extra: development.room_floor_area_m2 ?? 0,
    cut: short ? Math.max(0, missing - received - beyond) : 0, beyond: short ? beyond : 0,
    short: short ? missing : 0, shortShare: short ? formatNumber(100 * missing / target) : null,
  };

  const labels = messages.developTable;
  const far = (floorArea: number | null | undefined) =>
    plot === null || floorArea === null || floorArea === undefined ? undefined
      : labels.farShare(formattedNumber(Math.round(100 * floorArea / plot) / 100));          // FAR to two decimals
  const coverage = (footprint: number) => (plot === null ? undefined : labels.plotShare(formatNumber(100 * footprint / plot)));
  const hasRules = target !== null || cap !== null || options.heightLimit !== null;
  const transfer = development.transfer ?? null;
  const rows: DevelopRow[] = [];
  if (hasRules) {
    rows.push({ kind: "rules", label: labels.rules, floorArea: number(target), floorShare: far(target), footprint: number(cap),
                footprintShare: cap === null ? undefined : coverage(cap), storeys: NONE, height: number(options.heightLimit) });
  }
  rows.push({ kind: "envelope", label: hasRules ? labels.envelope : labels.envelopeOnly, floorArea: number(development.capacity_m2),
              floorShare: far(development.capacity_m2), footprint: number(development.capacity_footprint_m2),
              storeys: number(development.capacity_storeys), height: NONE });
  const within = development.within_rules;
  if (hasRules && within !== undefined) {
    rows.push({ kind: "within", label: labels.within, floorArea: number(within.floor_area_m2), floorShare: far(within.floor_area_m2),
                footprint: number(within.footprint_m2), footprintShare: coverage(within.footprint_m2), storeys: number(within.storeys),
                height: number(within.height_m) });
  }
  rows.push({ kind: "form", label: labels.form, floorArea: number(options.reached), floorShare: far(options.reached),
              footprint: number(development.footprint_m2), footprintShare: coverage(development.footprint_m2),
              storeys: number(development.storeys), height: number(development.height_m) });
  const room = development.room_floor_area_m2 ?? 0;
  if (target !== null || cap !== null || room > 0) {
    rows.push({ kind: "room", label: labels.room, floorArea: formatNumber(room), floorShare: far(room), footprint: "", storeys: "", height: "" });
  }
  if (transfer !== null && transfer.received_m2 > 0) {
    rows.push({ kind: "received", label: labels.received, floorArea: number(transfer.received_m2), floorShare: far(transfer.received_m2),
                footprint: "", storeys: "", height: "" });
  }
  const cut = development.envelope_cut ?? null;
  if (cut !== null) {
    rows.push({ kind: "outside", label: labels.outside, floorArea: number(cut.floor_area_m2), floorShare: far(cut.floor_area_m2),
                footprint: "", storeys: "", height: "" });
    if (cut.still_short_m2 > module) rows.push({ kind: "beyond", label: labels.beyond, floorArea: number(cut.still_short_m2), footprint: "", storeys: "", height: "" });
  }
  const notes = options.terrain ? [messages.developSlopedGround] : [];
  return { meter, limit, rows, sites: sitesOf(development, module), steps: stepsOf(development, options), storeys: storeysOf(development), notes };
}

/** What a site misses of its FAR, or 0 within one module's floor area of it (or without a FAR). */
function siteShort(site: DevelopmentOfSite, module: number): number {
  return site.floor_area_target === null || site.floor_area_target - site.floor_area_m2 <= module ? 0 : site.floor_area_target - site.floor_area_m2;
}

function sitesOf(development: Development, module: number): DevelopReport["sites"] {
  const sites = development.sites ?? null;
  if (sites === null) return null;
  const transfer = development.transfer ?? null;
  const shortOf = (site: DevelopmentOfSite) => siteShort(site, module);
  const rows = sites.map((site): SiteRow => ({
    name: site.name,
    permits: site.floor_area_target === null ? messages.developNoFar : formatNumber(site.floor_area_target),
    reached: formatNumber(site.floor_area_m2),
    cut: site.envelope_cut === null ? "" : formatNumber(site.envelope_cut.floor_area_m2),
    extra: blankIfNone(site.room_floor_area_m2),
    received: blankIfNone(site.received_m2),
    limit: site.binding === null ? "" : messages.developLimitNames[site.binding],
    short: shortOf(site) > 0,
  }));
  const sum = (values: (number | undefined)[]) => values.reduce<number>((total, value) => total + (value ?? 0), 0);
  const targets = sites.map((site) => site.floor_area_target);
  const total: SiteRow = {
    name: messages.developAllSites,
    permits: targets.every((value) => value === null) ? messages.developNoFar : formatNumber(sum(targets.map((value) => value ?? 0))),
    reached: formatNumber(sum(sites.map((site) => site.floor_area_m2))),
    cut: blankIfNone(sum(sites.map((site) => site.envelope_cut?.floor_area_m2))),
    extra: blankIfNone(sum(sites.map((site) => site.room_floor_area_m2))),
    received: blankIfNone(sum(sites.map((site) => site.received_m2))),
    limit: "", short: false,
  };
  // What the short sites miss against the extra of the sites that are not short: the floor area a transfer could move
  const missing = sum(sites.map(shortOf));
  const extra = sum(sites.filter((site) => shortOf(site) === 0).map((site) => site.room_floor_area_m2));
  const short = transfer !== null ? transfer.short_m2 : missing;
  const balance: SiteBalance | null = short <= 0 ? null : {
    short, extra: transfer !== null ? extra + transfer.received_m2 : extra,          // the extra before the transfer took from it
    transferable: Math.min(short, transfer !== null ? extra + transfer.received_m2 : extra),
    received: transfer === null ? null : transfer.received_m2,
  };
  return { rows, total, transfer: transfer !== null, balance };
}

function stepsOf(development: Development, options: DevelopFiguresOptions): StepRow[] | null {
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
  return steps.map((step, index) => ({
    name: messages.shapeStepShortNames[index] ?? formattedNumber(step.allocation),
    index,
    floorM2: step.floor_area_m2,
    shortM2: step.short_m2 === null ? null : step.short_m2 <= module ? 0 : step.short_m2,
    buildable: formatNumber(step.floor_area_m2),
    short: step.short_m2 === null ? NONE : step.short_m2 <= module ? "0" : formatNumber(step.short_m2),
    cut: step.cut_m2 > 0 ? formatNumber(step.cut_m2) : "0",
    storeys: number(step.storeys),
    current: index === current,
    least: index === least,
  }));
}

function storeysOf(development: Development): DevelopReport["storeys"] {
  const storeys = development.per_storey ?? [];
  if (storeys.length === 0) return null;
  const metres = (value: number) => formattedNumber(Math.round(value * 10) / 10);
  return {
    rows: storeys.map((row) => ({ number: row.storey + 1, label: messages.storeyRowLabel(row.storey + 1), bottom: metres(row.bottom_m), floor: blankIfNone(row.floor_m2),
                                  extra: blankIfNone(row.extra_m2), cut: blankIfNone(row.cut_m2), received: blankIfNone(row.received_m2),
                                  floorM2: row.floor_m2, extraM2: row.extra_m2, cutM2: row.cut_m2, receivedM2: row.received_m2 })),
    extra: storeys.some((row) => row.extra_m2 > 0),
    cut: storeys.some((row) => row.cut_m2 > 0),
    received: storeys.some((row) => row.received_m2 > 0),
  };
}
