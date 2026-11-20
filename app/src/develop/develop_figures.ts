// The results of the Develop workspace (design/develop-workspace.md), from the development block of the massing's plates.json:
// three tiles (what FAR permits, what the carved envelope holds, what the trimmed form reaches); a verdict (how much of FAR this form
// reaches, short when more than a module's floor area is missing; how much more the envelope holds; the limit that binds); the key
// of the view, one line per thing drawn with its numbers (this form in blue; in green the room it could still take in the envelope
// within coverage, if FAR allowed it; in red the floors it needs beyond the envelope to reach FAR); and short notes. A figure whose
// numbers are not set is left out.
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
  /** The plot area is a typed value (neither the drawn sites' area nor the maximum volume's footprint). */
  typedPlotArea: boolean;
  /** The project has a terrain. */
  terrain: boolean;
}

/** What a line of the key stands for: its swatch is the colour of that layer in the view. */
export type KeyKind = "form" | "room" | "outside";

export interface DevelopReport {
  tiles: { label: string; value: string; unit: string }[];
  verdict: { text: string; short: boolean } | null;
  key: { kind: KeyKind; text: string }[];
  /** One row per site with rules per site: what FAR permits it, what its form reaches, what the envelope cuts, its limit. */
  sites: { name: string; permits: string; reached: string; cut: string; limit: string; short: boolean }[] | null;
  notes: string[];
}

const SQUARE_METRES = messages.units.squareMetres;
const area = (value: number) => formatNumber(value, SQUARE_METRES);

export function developReport(development: Development, options: DevelopFiguresOptions): DevelopReport {
  const { plot_area: plot, floor_area_target: target, footprint_cap: cap, binding } = development;
  const tiles = [
    ...(target === null ? [] : [{ label: messages.developTiles.farPermits, value: formatNumber(target), unit: SQUARE_METRES }]),
    { label: messages.developTiles.envelopeHolds, value: formatNumber(development.capacity_m2), unit: SQUARE_METRES },
    { label: messages.developTiles.thisForm, value: formatNumber(options.reached), unit: SQUARE_METRES },
  ];
  // Trimming lands on whole modules, so a form within one module's floor area of the target reaches it.
  const module = development.module_m ** 2;
  const short = target !== null && target - options.reached > module;
  const reachedLine = target === null ? null
    : messages.developFormReaches(formatNumber(options.reached), area(target), short ? area(target - options.reached) : null);
  const moreLine = target !== null && development.capacity_m2 > target ? messages.developEnvelopeMore(area(development.capacity_m2 - target)) : null;
  const limit = binding === null ? null : messages.developLimitedBy[binding];
  const verdictParts = [reachedLine, moreLine, limit].filter((part): part is string => part !== null);
  const verdict = verdictParts.length === 0 ? null : { text: verdictParts.join(" "), short };

  const share = plot === null ? null : formatNumber(100 * development.footprint_m2 / plot);
  const key: DevelopReport["key"] = [{
    kind: "form",
    text: messages.developKey.form(area(options.reached), area(development.footprint_m2), share, development.storeys, formatNumber(development.height_m)),
  }];
  const room = development.room_floor_area_m2 ?? 0;
  if (room > 0) key.push({ kind: "room", text: messages.developKey.room(area(room), cap !== null) });
  const cut = development.envelope_cut ?? null;
  if (cut !== null) {
    const stillShort = cut.still_short_m2 > module ? ` ${messages.developKey.stillShort(area(cut.still_short_m2))}` : "";
    key.push({ kind: "outside", text: messages.developKey.outside(area(cut.floor_area_m2)) + stillShort });
  }
  const notes = [
    ...(cap === null ? [] : [messages.developCoverageNote(area(cap))]),
    messages.developEnvelopeFilled(area(development.capacity_footprint_m2), development.capacity_storeys, formatNumber(development.module_m)),
    ...(options.typedPlotArea ? [messages.developMaxVolumeCovers(area(development.max_volume_footprint_m2))] : []),
    ...(options.terrain ? [messages.developSlopedGround] : []),
  ];
  const sites = (development.sites ?? null)?.map((site) => ({
    name: site.name,
    permits: site.floor_area_target === null ? messages.developNoFar : formatNumber(site.floor_area_target),
    reached: formatNumber(site.floor_area_m2),
    cut: site.envelope_cut === null ? "" : formatNumber(site.envelope_cut.floor_area_m2),
    limit: site.binding === null ? "" : messages.developLimitNames[site.binding],
    short: site.floor_area_target !== null && site.floor_area_target - site.floor_area_m2 > module,
  })) ?? null;
  return { tiles, verdict, key, sites, notes };
}
