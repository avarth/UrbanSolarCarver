// The figures of the Develop workspace (design/develop-workspace.md): from the development block of the massing's plates.json, what
// the rules permit, what the carved envelope holds at this module, what the trimmed form reaches, whether the envelope holds more or
// less than FAR permits, and which limit binds. A sentence whose numbers are not set is left out.
import { formatNumber, formattedNumber } from "../format_numbers";
import { messages } from "../messages";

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
}

export interface DevelopFiguresOptions {
  /** The floor area of the plates built (plates.json total_floor_area_m2). */
  reached: number;
  /** The plot area is typed (a mesh maximum volume), not the drawn sites' area. */
  typedPlotArea: boolean;
  /** The project has a terrain. */
  terrain: boolean;
}

const area = (value: number) => formatNumber(value, messages.units.squareMetres);

export function developFigures(development: Development, options: DevelopFiguresOptions): string[] {
  const { plot_area: plot, floor_area_target: target, footprint_cap: cap, binding } = development;
  const lines: string[] = [];
  if (target !== null && plot !== null) {
    lines.push(messages.developRulesPermit(area(target), formattedNumber(target / plot), area(plot), cap === null ? null : area(cap)));
  } else if (cap !== null) {
    lines.push(messages.developCoverageOnly(area(cap)));
  }
  lines.push(messages.developEnvelopeHolds(area(development.capacity_m2), formattedNumber(development.module_m),
                                           area(development.capacity_footprint_m2), development.capacity_storeys));
  const share = plot === null ? null : formatNumber(100 * development.footprint_m2 / plot);
  lines.push(messages.developThisForm(area(options.reached), area(development.footprint_m2), share, development.storeys,
                                      formatNumber(development.height_m)));
  if (target !== null) {
    lines.push(development.capacity_m2 >= target
      ? messages.developEnvelopeMore(area(development.capacity_m2 - target))
      : messages.developEnvelopeShort(formatNumber(development.capacity_m2), area(target), area(target - development.capacity_m2)));
  }
  if (binding !== null) lines.push(messages.developLimitedBy[binding]);
  if (options.typedPlotArea) lines.push(messages.developMaxVolumeCovers(area(development.max_volume_footprint_m2)));
  if (options.terrain) lines.push(messages.developSlopedGround);
  return lines;
}
