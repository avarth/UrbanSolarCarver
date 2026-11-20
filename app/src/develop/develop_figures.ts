// The results of the Develop workspace (design/develop-workspace.md), from the development block of the massing's plates.json:
// three tiles (what FAR permits, what the carved envelope holds, what the trimmed form reaches); a verdict (how much of FAR this form
// reaches, short when more than a module's floor area is missing; how much more the envelope holds; the limit that binds); the key
// of the view, one line per thing drawn with its numbers (this form in blue, the room the envelope leaves in green, what the envelope
// cuts from the form FAR asks in red); and short notes. A figure whose numbers are not set is left out.
import { formatNumber } from "../format_numbers";
import { messages } from "../messages";

export interface SiteForm {
  floor_area_m2: number;
  footprint_m2: number;
  storeys: number;
  height_m: number;
  outside_floor_area_m2: number;
  outside_share: number;
  binding: Development["binding"];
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
  /** The form FAR asks in the site without the carving, when the envelope holds less (outside.obj draws its part outside). */
  site_form?: SiteForm | null;
  /** The floor area of the envelope's modules this form leaves unused (room.obj draws them). */
  room_floor_area_m2?: number;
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
  if (room > 0) key.push({ kind: "room", text: messages.developKey.room(area(room)) });
  const site = development.site_form ?? null;
  if (site !== null) {
    const beyond = target !== null && target - site.floor_area_m2 > module
      ? ` ${messages.developKey.beyondMaxVolume(formatNumber(site.floor_area_m2), area(target))}` : "";
    key.push({
      kind: "outside",
      text: messages.developKey.outside(area(site.outside_floor_area_m2), formatNumber(100 * site.outside_share), area(site.floor_area_m2),
                                        site.storeys, formatNumber(site.height_m)) + beyond,
    });
  }
  const notes = [
    ...(cap === null ? [] : [messages.developCoverageNote(area(cap))]),
    messages.developEnvelopeFilled(area(development.capacity_footprint_m2), development.capacity_storeys, formatNumber(development.module_m)),
    ...(options.typedPlotArea ? [messages.developMaxVolumeCovers(area(development.max_volume_footprint_m2))] : []),
    ...(options.terrain ? [messages.developSlopedGround] : []),
  ];
  return { tiles, verdict, key, notes };
}
