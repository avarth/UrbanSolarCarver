// The charts of the project report as SVG text, drawn from the figures the panels show: volume after each criterion, a criterion's
// scores with its cutoff, its sky dome, the view kept along its rule, the massing's storeys and its five options, and how a study's
// values spread. Each takes numbers and words and reads nothing else. The colours are the app's light ones, written out, since the
// report is read outside the app.
import { formattedNumber } from "../format_numbers";
import { skyPatchOutline, skyPatchShares } from "../viewer/sky_dome";

export const REPORT_COLOURS = { ink: "#1f2a30", muted: "#5e6b72", line: "#d5dbdb", accent: "#2f5d7c", carved: "#c8553d", grey: "#a9b4b5",
                                sun: "#f2b632", storeyLow: "#dfe6ea" } as const;

const WIDTH = 720;

export function escapeHtml(value: string): string {
  return value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

const place = (value: number) => String(Number(value.toFixed(2)));

function label(x: number, y: number, value: string, options: { anchor?: "start" | "middle" | "end"; strong?: boolean; muted?: boolean } = {}): string {
  const classes = [options.strong ? "strong" : "", options.muted ? "muted" : ""].filter((name) => name !== "").join(" ");
  return `<text x="${place(x)}" y="${place(y)}" text-anchor="${options.anchor ?? "start"}"${classes === "" ? "" : ` class="${classes}"`}>${escapeHtml(value)}</text>`;
}

const block = (x: number, y: number, width: number, height: number, colour: string, title = "") =>
  `<rect x="${place(x)}" y="${place(y)}" width="${place(Math.max(0, width))}" height="${place(Math.max(0, height))}" fill="${colour}">${title === "" ? "" : `<title>${escapeHtml(title)}</title>`}</rect>`;

const line = (x1: number, y1: number, x2: number, y2: number, colour: string, extra = "") =>
  `<line x1="${place(x1)}" y1="${place(y1)}" x2="${place(x2)}" y2="${place(y2)}" stroke="${colour}"${extra}/>`;

function svg(width: number, height: number, name: string, parts: string[]): string {
  return `<svg viewBox="0 0 ${width} ${place(height)}" style="max-width:${width}px" role="img" aria-label="${escapeHtml(name)}">${parts.join("")}</svg>`;
}

/** A round step that cuts *top* into about *count* parts. */
export function tickStep(top: number, count: number): number {
  if (!(top > 0)) return 1;
  const rough = top / count;
  const power = 10 ** Math.floor(Math.log10(rough));
  return [1, 2, 5, 10].map((factor) => factor * power).find((step) => step >= rough * 0.999) ?? 10 * power;
}

function ticksUpTo(top: number, count: number): number[] {
  const step = tickStep(top, count);
  return Array.from({ length: Math.floor(top / step + 1e-9) + 1 }, (_, index) => index * step);
}

export interface BarRow {
  label: string;
  /** The parts of the bar from the left, each with its colour. */
  parts: { value: number; colour: string; title?: string }[];
  /** The figure at the bar's end. */
  figure: string;
}

/** Horizontal bars on one scale from 0, each with its label before it, or above it for long names (*labelsAbove*), and its figure after it. */
export function barsChart(name: string, rows: BarRow[], { labelWidth = 220, barHeight = 18, gap = 10, labelsAbove = false } = {}): string {
  const totals = rows.map(({ parts }) => parts.reduce((sum, part) => sum + part.value, 0));
  const longest = Math.max(...totals, 1e-9), figureWidth = 120, left = labelsAbove ? 0 : labelWidth, above = labelsAbove ? 20 : 0;
  const scale = (WIDTH - left - figureWidth) / longest, pitch = above + barHeight + gap;
  return svg(WIDTH, rows.length * pitch, name, rows.flatMap((row, index) => {
    const y = index * pitch + above + gap / 2;
    let x = left;
    const bars = row.parts.filter(({ value }) => value > 0).map((part) => {
      const width = part.value * scale;
      const bar = block(x, y, Math.max(1, width - 2), barHeight, part.colour, part.title ?? "");
      x += width;
      return bar;
    });
    const textY = y + barHeight / 2 + 4.5;
    return [labelsAbove ? label(0, y - 6, row.label) : label(labelWidth - 12, textY, row.label, { anchor: "end" }), ...bars, label(x + 6, textY, row.figure, { strong: true })];
  }));
}

export interface SpreadBin {
  lower: number;
  upper: number;
  /** The heights of the parts of the column, from the axis up. */
  parts: number[];
}

/** Columns over a range of values, each stacked from its parts, with an optional named line at a value (a cutoff, a target). */
export function columnsChart({ name, bins, colours, axis, countAxis, mark, formatCount = formattedNumber }:
  { name: string; bins: SpreadBin[]; colours: string[]; axis: string; countAxis: string; mark?: { at: number; label: string } | null; formatCount?: (value: number) => string }): string {
  if (bins.length === 0) return "";
  const height = 240, left = 70, right = 16, top = 40, bottom = 46;
  const low = bins[0].lower, high = bins[bins.length - 1].upper > low ? bins[bins.length - 1].upper : low + 1;
  const highest = Math.max(...bins.map(({ parts }) => parts.reduce((sum, part) => sum + part, 0)), 1e-9);
  const x = (value: number) => left + ((value - low) / (high - low)) * (WIDTH - left - right);
  const floor = height - bottom, tall = floor - top;
  const columns = bins.flatMap((bin) => {
    const upper = bin.upper > bin.lower ? bin.upper : high;
    let y = floor;
    return bin.parts.map((part, index) => {
      const size = (part / highest) * tall;
      y -= size;
      return size <= 0 ? "" : block(x(bin.lower) + 0.75, y, x(upper) - x(bin.lower) - 1.5, size, colours[index], `${formattedNumber(bin.lower)} to ${formattedNumber(upper)}: ${formatCount(part)}`);
    });
  });
  const counts = ticksUpTo(highest, 3).flatMap((tick) => {
    const y = floor - (tick / highest) * tall;
    return [line(left, y, WIDTH - right, y, REPORT_COLOURS.line), label(left - 8, y + 4, formatCount(tick), { anchor: "end", muted: true })];
  });
  const step = tickStep(high - low, 6), first = Math.ceil(low / step - 1e-9);
  const values = Array.from({ length: Math.max(0, Math.floor(high / step + 1e-9) - first + 1) }, (_, index) => (first + index) * step)
    .map((tick) => label(x(tick), floor + 18, formattedNumber(tick), { anchor: "middle", muted: true }));
  const marked = mark == null || mark.at < low || mark.at > high ? [] : [
    line(x(mark.at), top - 8, x(mark.at), floor, REPORT_COLOURS.ink, ` stroke-width="1.5" stroke-dasharray="6 4"`),
    label(x(mark.at) + (x(mark.at) > WIDTH * 0.7 ? -6 : 6), top - 10, mark.label, { anchor: x(mark.at) > WIDTH * 0.7 ? "end" : "start", strong: true }),
  ];
  return svg(WIDTH, height, name, [...counts, ...columns, line(left, floor, WIDTH - right, floor, REPORT_COLOURS.muted), ...values, ...marked,
    label(left - 60, 14, countAxis, { muted: true }), label((left + WIDTH - right) / 2, height - 6, axis, { anchor: "middle", muted: true })]);
}

export interface CurveSeries {
  name: string;
  colour: string;
  /** Shares from 0 to 1, one for each place along the axis. */
  shares: number[];
}

/** Shares (0 to 100 %) along a value, one line each named at its end, with a named line at the value chosen. */
export function curvesChart({ name, places, series, axis, mark }:
  { name: string; places: number[]; series: CurveSeries[]; axis: string; mark: { at: number; label: string } }): string {
  if (places.length < 2) return "";
  const height = 240, left = 52, right = 90, top = 30, bottom = 46, floor = height - bottom;
  const low = places[0], high = places[places.length - 1];
  const x = (value: number) => left + ((value - low) / (high - low || 1)) * (WIDTH - left - right);
  const y = (share: number) => floor - share * (floor - top);
  const ends = series.map(({ shares }) => y(shares[shares.length - 1]) + 4);
  if (ends.length === 2 && Math.abs(ends[0] - ends[1]) < 16) {
    const middle = (ends[0] + ends[1]) / 2, down = ends[0] >= ends[1] ? 1 : -1;
    ends[0] = middle + 8 * down;
    ends[1] = middle - 8 * down;
  }
  const step = tickStep(high - low, 6), first = Math.ceil(low / step - 1e-9);
  return svg(WIDTH, height, name, [
    ...[0, 0.5, 1].flatMap((share) => [line(left, y(share), WIDTH - right, y(share), REPORT_COLOURS.line), label(left - 8, y(share) + 4, `${share * 100}\u00a0%`, { anchor: "end", muted: true })]),
    ...Array.from({ length: Math.max(0, Math.floor(high / step + 1e-9) - first + 1) }, (_, index) => (first + index) * step)
      .map((tick) => label(x(tick), floor + 18, formattedNumber(tick), { anchor: "middle", muted: true })),
    line(x(mark.at), top - 8, x(mark.at), floor, REPORT_COLOURS.ink, ` stroke-width="1.5" stroke-dasharray="6 4"`),
    label(x(mark.at) + (x(mark.at) > WIDTH * 0.6 ? -6 : 6), top - 12, mark.label, { anchor: x(mark.at) > WIDTH * 0.6 ? "end" : "start", strong: true }),
    ...series.flatMap(({ name: lineName, colour, shares }, index) => [
      `<polyline fill="none" stroke="${colour}" stroke-width="2" stroke-linejoin="round" points="${shares.map((share, at) => `${place(x(places[at]))},${place(y(share))}`).join(" ")}"/>`,
      label(WIDTH - right + 8, ends[index], lineName)]),
    label((left + WIDTH - right) / 2, height - 6, axis, { anchor: "middle", muted: true }),
  ]);
}

function mixed(from: string, to: string, share: number): string {
  const channels = (hex: string) => [1, 3, 5].map((start) => parseInt(hex.slice(start, start + 2), 16));
  const start = channels(from), end = channels(to);
  return `#${start.map((channel, index) => Math.round(channel + (end[index] - channel) * share).toString(16).padStart(2, "0")).join("")}`;
}

const SKY_LOW = "#eef1ef";
export const skyColour = (share: number) => mixed(SKY_LOW, REPORT_COLOURS.sun, share);

/** The sky seen from below the zenith, north up: the horizon the rim, each patch in its share of the highest weight. *northDegrees*:
 *  the project's north, clockwise from +y. *compass*: the letters for north, east, south and west. */
export function skyChart(name: string, sky: { directions: number[][]; weights: number[] }, northDegrees: number, compass: readonly string[]): string {
  const size = 260, centre = size / 2, rim = 104;
  const at = (altitude: number, azimuth: number): [number, number] => {
    const away = ((90 - altitude) / 90) * rim, turn = ((azimuth - northDegrees) * Math.PI) / 180;
    return [centre + away * Math.sin(turn), centre - away * Math.cos(turn)];
  };
  const shares = skyPatchShares(sky.weights);
  const patches = sky.directions.map((direction, index) => {
    const { altitudeRange: [low, high], azimuthRange: [from, to] } = skyPatchOutline(direction);
    const colour = skyColour(shares[index]), title = `<title>${escapeHtml(formattedNumber(sky.weights[index]))}</title>`;
    if (to - from >= 360) return `<circle cx="${centre}" cy="${centre}" r="${place(((90 - low) / 90) * rim)}" fill="${colour}" stroke="#fff">${title}</circle>`;
    const steps = 6, azimuths = Array.from({ length: steps + 1 }, (_, step) => from + ((to - from) * step) / steps);
    const corners = [...azimuths.map((azimuth) => at(low, azimuth)), ...[...azimuths].reverse().map((azimuth) => at(high, azimuth))];
    return `<polygon points="${corners.map(([x, y]) => `${place(x)},${place(y)}`).join(" ")}" fill="${colour}" stroke="#fff" stroke-width="0.8">${title}</polygon>`;
  });
  const letters = compass.map((letter, index) => {
    const turn = (index * Math.PI) / 2;
    return label(centre + (rim + 14) * Math.sin(turn), centre - (rim + 14) * Math.cos(turn) + 4.5, letter, { anchor: "middle", strong: index === 0, muted: index !== 0 });
  });
  return svg(size, size, name, [...patches, `<circle cx="${centre}" cy="${centre}" r="${rim}" fill="none" stroke="${REPORT_COLOURS.grey}"/>`, ...letters]);
}

/** The options from vertical to spread as blocks: each one's height against its footprint on one scale, its storeys as lines, its floor
 *  area and name under it; the one built in the accent colour. */
export function optionsChart(name: string, options: { name: string; figure: string; footprintM2: number; heightM: number; storeys: number; current: boolean }[], currentWord: string): string {
  const tallest = Math.max(...options.map(({ heightM }) => heightM), 1e-9), widest = Math.max(...options.map(({ footprintM2 }) => footprintM2), 1e-9);
  const slot = WIDTH / Math.max(1, options.length), top = 26, floor = 170;
  return svg(WIDTH, floor + 48, name, [line(0, floor, WIDTH, floor, REPORT_COLOURS.muted), ...options.flatMap((option, index) => {
    const centre = slot * (index + 0.5), width = (option.footprintM2 / widest) * slot * 0.75, height = (option.heightM / tallest) * (floor - top);
    const storeyLines = Array.from({ length: Math.max(0, option.storeys - 1) }, (_, storey) => {
      const y = floor - (height * (storey + 1)) / option.storeys;
      return line(centre - width / 2, y, centre + width / 2, y, "#ffffff");
    });
    return [block(centre - width / 2, floor - height, width, height, option.current ? REPORT_COLOURS.accent : REPORT_COLOURS.grey), ...storeyLines,
            ...(option.current ? [label(centre, floor - height - 8, currentWord, { anchor: "middle", strong: true })] : []),
            label(centre, floor + 18, option.figure, { anchor: "middle", strong: true }), label(centre, floor + 36, option.name, { anchor: "middle", muted: true })];
  })]);
}

/** *values* counted in *count* steps of equal width from *low* to *high*, as shares of all values (0 to 1); one beyond an end in that end's step. */
export function spreadOf(values: Float32Array, low: number, high: number, count: number): number[] {
  const shares = new Array<number>(count).fill(0);
  if (values.length === 0 || !(high > low)) return shares;
  for (const value of values) shares[Math.min(count - 1, Math.max(0, Math.floor(((value - low) / (high - low)) * count)))] += 1;
  return shares.map((held) => held / values.length);
}

/** How one set of points spreads in two cases: for each step of values a grey column for *before* and one in the accent for *after*. */
export function pairedColumnsChart({ name, low, high, before, after, axis, countAxis, mark }:
  { name: string; low: number; high: number; before: number[]; after: number[]; axis: string; countAxis: string; mark?: { at: number; label: string } | null }): string {
  const height = 230, left = 52, right = 16, top = 40, floor = height - 46, count = before.length;
  const highest = Math.max(...before, ...after, 1e-9), slot = (WIDTH - left - right) / count;
  const tall = (share: number) => (share / highest) * (floor - top);
  const x = (value: number) => left + ((value - low) / (high - low || 1)) * (WIDTH - left - right);
  const step = tickStep(highest * 100, 3);
  const tickCount = Math.floor((highest * 100) / step + 1e-9) + 1;
  return svg(WIDTH, height, name, [
    ...Array.from({ length: tickCount }, (_, index) => index * step).flatMap((percent) => {
      const y = floor - tall(percent / 100);
      return [line(left, y, WIDTH - right, y, REPORT_COLOURS.line), label(left - 8, y + 4, `${formattedNumber(percent)}\u00a0%`, { anchor: "end", muted: true })];
    }),
    ...before.map((share, index) => block(left + slot * index + slot * 0.12, floor - tall(share), slot * 0.36, tall(share), REPORT_COLOURS.grey)),
    ...after.map((share, index) => block(left + slot * index + slot * 0.52, floor - tall(share), slot * 0.36, tall(share), REPORT_COLOURS.accent)),
    line(left, floor, WIDTH - right, floor, REPORT_COLOURS.muted),
    ...ticksUpTo(high, 6).filter((tick) => tick >= low).map((tick) => label(x(tick), floor + 18, formattedNumber(tick), { anchor: "middle", muted: true })),
    ...(mark == null || mark.at < low || mark.at > high ? [] : [
      line(x(mark.at), top - 8, x(mark.at), floor, REPORT_COLOURS.ink, ` stroke-width="1.5" stroke-dasharray="6 4"`),
      label(x(mark.at) + (x(mark.at) > WIDTH * 0.7 ? -6 : 6), top - 10, mark.label, { anchor: x(mark.at) > WIDTH * 0.7 ? "end" : "start", strong: true })]),
    label(0, 14, countAxis, { muted: true }), label((left + WIDTH - right) / 2, height - 6, axis, { anchor: "middle", muted: true }),
  ]);
}
