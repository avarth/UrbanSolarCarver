// The results of the Develop workspace (design/develop-workspace.md), from the development block of the massing's plates.json: a
// status line (how this form stands against FAR, the limit that binds) and one table: what the rules permit, what the envelope holds,
// this form, the extra the envelope still holds within the rules and the floors it cuts (the view's three colours), each as floor
// area, footprint, storeys and height where they apply. With rules per site, a row per site. A figure that is not set reads "–".
import { formatNumber } from "../format_numbers";
import { messages } from "../messages";

export interface EnvelopeCut {
  /** The floors this form needs beyond the envelope to reach FAR, within coverage, the height limit and the maximum volume. */
  floor_area_m2: number;
  /** What FAR permits that does not fit even then. */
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
}

export interface DevelopFiguresOptions {
  /** The floor area of the plates built (plates.json total_floor_area_m2). */
  reached: number;
  /** The height limit of the rules (one plot); null without one, or with rules per site. */
  heightLimit: number | null;
  /** The project has a terrain. */
  terrain: boolean;
}

/** A row of the results table; the rows of the view's three colours carry their swatch. */
export type RowKind = "rules" | "envelope" | "form" | "room" | "outside" | "beyond";

export interface DevelopRow {
  kind: RowKind;
  label: string;
  floorArea: string;
  footprint: string;
  /** The footprint's share of the plot ("60 % of plot"), under the footprint; absent when there is none. */
  footprintShare?: string;
  storeys: string;
  height: string;
}

export interface DevelopReport {
  /** How this form stands against FAR and the limit that binds ("2 732 m² short of FAR, limited by coverage."); null with neither. */
  status: { text: string; short: boolean } | null;
  rows: DevelopRow[];
  /** One row per site with rules per site: what FAR permits it, what its form reaches, what the envelope cuts, its limit. */
  sites: { name: string; permits: string; reached: string; cut: string; limit: string; short: boolean }[] | null;
  notes: string[];
}

const NONE = "–";
const number = (value: number | null | undefined) => (value === null || value === undefined ? NONE : formatNumber(value));

export function developReport(development: Development, options: DevelopFiguresOptions): DevelopReport {
  const { plot_area: plot, floor_area_target: target, footprint_cap: cap, binding } = development;
  // Trimming lands on whole modules, so a form within one module's floor area of the target reaches it.
  const module = development.module_m ** 2;
  const short = target !== null && target - options.reached > module;
  const against = target === null ? null : short ? messages.developStatus.short(formatNumber(target - options.reached)) : messages.developStatus.met;
  const limit = binding === null ? null : messages.developLimitPhrases[binding];
  const statusText = against === null ? (limit === null ? null : messages.developStatus.limitOnly(limit))
    : limit === null ? `${against}.` : messages.developStatus.withLimit(against, limit);
  const status = statusText === null ? null : { text: statusText, short };

  const labels = messages.developTable;
  const share = plot === null ? undefined : labels.plotShare(formatNumber(100 * development.footprint_m2 / plot));
  const rows: DevelopRow[] = [];
  if (target !== null || cap !== null || options.heightLimit !== null) {
    rows.push({ kind: "rules", label: labels.rules, floorArea: number(target), footprint: number(cap), storeys: NONE, height: number(options.heightLimit) });
  }
  rows.push({ kind: "envelope", label: labels.envelope, floorArea: number(development.capacity_m2), footprint: number(development.capacity_footprint_m2),
              storeys: number(development.capacity_storeys), height: NONE });
  rows.push({ kind: "form", label: labels.form, floorArea: number(options.reached), footprint: number(development.footprint_m2), footprintShare: share,
              storeys: number(development.storeys), height: number(development.height_m) });
  const room = development.room_floor_area_m2 ?? 0;
  if (room > 0) rows.push({ kind: "room", label: labels.room, floorArea: number(room), footprint: "", storeys: "", height: "" });
  const cut = development.envelope_cut ?? null;
  if (cut !== null) {
    rows.push({ kind: "outside", label: labels.outside, floorArea: number(cut.floor_area_m2), footprint: "", storeys: "", height: "" });
    if (cut.still_short_m2 > module) rows.push({ kind: "beyond", label: labels.beyond, floorArea: number(cut.still_short_m2), footprint: "", storeys: "", height: "" });
  }
  const notes = options.terrain ? [messages.developSlopedGround] : [];
  const sites = (development.sites ?? null)?.map((site) => ({
    name: site.name,
    permits: site.floor_area_target === null ? messages.developNoFar : formatNumber(site.floor_area_target),
    reached: formatNumber(site.floor_area_m2),
    cut: site.envelope_cut === null ? "" : formatNumber(site.envelope_cut.floor_area_m2),
    limit: site.binding === null ? "" : messages.developLimitNames[site.binding],
    short: site.floor_area_target !== null && site.floor_area_target - site.floor_area_m2 > module,
  })) ?? null;
  return { status, rows, sites, notes };
}
