// The charts of the project report as SVG text, drawn from the figures the panels show: the chain of criteria as a process, volume after each criterion, a criterion's
// scores with its cutoff, its sky dome, the view kept along its rule, the massing's storeys and its five options, and a
// study's values by the way the surfaces face. Each takes numbers and words and reads nothing else. The colours are the app's light ones, written out, since the
// report is read outside the app.
import { formattedNumber } from "../format_numbers";
import { skyPatchOutline, skyPatchShares } from "../viewer/sky_dome";

export const REPORT_COLOURS = { ink: "#1f2a30", muted: "#5e6b72", line: "#d5dbdb", accent: "#2f5d7c", carved: "#c8553d", grey: "#a9b4b5",
                                sun: "#f2b632", volume: "#8f979b", context: "#b9c1c4", terrain: "#cfc8b8", storeyLow: "#dfe6ea" } as const;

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

/** Shares (0 to 100 %) along a value, one line each named at its end, with a named line at the value chosen when
 *  it is on the axis. */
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
    ...(mark.at < low || mark.at > high ? [] : [
      line(x(mark.at), top - 8, x(mark.at), floor, REPORT_COLOURS.ink, ` stroke-width="1.5" stroke-dasharray="6 4"`),
      label(x(mark.at) + (x(mark.at) > WIDTH * 0.6 ? -6 : 6), top - 12, mark.label, { anchor: x(mark.at) > WIDTH * 0.6 ? "end" : "start", strong: true })]),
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
/** The colour of a share (0 to 1), from pale to the accent. */
export const shareColour = (share: number) => mixed(SKY_LOW, REPORT_COLOURS.accent, Math.min(1, Math.max(0, share)));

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

/** Whether white text reads better than dark text on *colour* (#rrggbb). */
function needsLightText(colour: string): boolean {
  const [red, green, blue] = [1, 3, 5].map((start) => parseInt(colour.slice(start, start + 2), 16));
  return 0.299 * red + 0.587 * green + 0.114 * blue < 140;
}

/** One figure for each way a surface can face: flat surfaces facing up in the centre, the eight compass directions around it, north up,
 *  each cell in its colour with its figure written in it. A direction without surfaces is an empty cell. *compass*: the letters of the
 *  eight directions from north, clockwise. */
export function orientationChart(name: string, { up, around, compass }: { up: OrientationCell | null; around: (OrientationCell | null)[]; compass: readonly string[] }): string {
  const size = 310, centre = size / 2, rim = 128, inner = 50;
  const corner = (radius: number, eighth: number): string => {
    const turn = ((eighth - 0.5) * Math.PI) / 4;
    return `${place(centre + radius * Math.sin(turn))},${place(centre - radius * Math.cos(turn))}`;
  };
  const cell = (points: string[], x: number, y: number, held: OrientationCell | null) =>
    `<polygon points="${points.join(" ")}" fill="${held === null ? "#f4f6f6" : held.colour}" stroke="#fff" stroke-width="2"/>`
    + (held === null ? "" : `<text x="${place(x)}" y="${place(y + 4.5)}" text-anchor="middle" style="fill:${needsLightText(held.colour) ? "#ffffff" : REPORT_COLOURS.ink}">${escapeHtml(held.figure)}</text>`);
  const eighths = Array.from({ length: 8 }, (_, eighth) => eighth);
  return svg(size, size, name, [
    ...eighths.map((eighth) => {
      const turn = (eighth * Math.PI) / 4, middle = ((rim + inner) / 2) * Math.cos(Math.PI / 8);
      return cell([corner(inner, eighth), corner(rim, eighth), corner(rim, eighth + 1), corner(inner, eighth + 1)],
                  centre + middle * Math.sin(turn), centre - middle * Math.cos(turn), around[eighth] ?? null);
    }),
    cell(eighths.map((eighth) => corner(inner, eighth)), centre, centre, up),
    ...eighths.map((eighth) => {
      const turn = (eighth * Math.PI) / 4, away = rim * Math.cos(Math.PI / 8) + 16;
      return label(centre + away * Math.sin(turn), centre - away * Math.cos(turn) + 4.5, compass[eighth], { anchor: "middle", strong: eighth === 0, muted: eighth !== 0 });
    }),
  ]);
}

/** A cell of an orientation chart. */
export interface OrientationCell {
  colour: string;
  figure: string;
}

/** A line of a box of the chain chart: *strong* for a name or a figure, *muted* for what goes with it. */
export interface ChainLine {
  text: string;
  strong?: boolean;
  muted?: boolean;
}

/** A criterion of the chain chart. */
export interface ChainStep {
  name: string;
  /** The mode's name ("Sun hours"), written under the criterion's. */
  mode: string;
  colour: string;
  /** What is set for the criterion, in the box before it, and what its carving gives, in the box after it: three lines each at most. */
  inputs: ChainLine[];
  outputs: ChainLine[];
}

/** The volume a chain starts with or ends in: its name, and its figures under it. */
export interface ChainVolume {
  title: string;
  lines: string[];
}

// The chain chart: a box before and a box after each criterion's own, which is wider. A box holds three lines of text, and more when
// the text beside a criterion needs them
const CHAIN = { sideWidth: 210, centreWidth: 240, columnGap: 30, rowGap: 30, padding: 10, bandWidth: 6, linePitch: 17, fewestLines: 3, arrowHead: 7, arrowGap: 4 } as const;
// The most a drawing of the chain is high. A drawing fills the width of the text, so its height on the page follows: beside its heading
// and its caption a page of the Word file (A4 with margins of 2 cm, the line of a picture a tenth higher than the picture) holds a drawing
// about 830 high, and a printed page about 910. A chain that needs more goes on in a further drawing.
const CHAIN_MOST_HEIGHT = 800;
const CHAIN_FILLS = { set: "#f4f6f6", criterion: "#ffffff", volume: "#e6edf2" } as const;
// A drawing cannot measure its text, so a line is broken by its count of letters: the widths of a letter of the report's 13 px text,
// strong and plain, and of its muted 12 px text, taken a little wide
const LETTER_WIDTH = { strong: 7.8, plain: 7.3, muted: 6.8 } as const;
const lettersIn = (width: number, { strong, muted }: { strong?: boolean; muted?: boolean }) =>
  Math.floor(width / (strong ? LETTER_WIDTH.strong : muted ? LETTER_WIDTH.muted : LETTER_WIDTH.plain));
/** The height of a box of the chain chart that holds *lineCount* lines of text. */
const chainBoxHeight = (lineCount: number) => 13 + CHAIN.linePitch * Math.max(CHAIN.fewestLines, lineCount);

/**
 * Where to cut *text* at *index* at the latest: one unit earlier where *index* falls between the two units of one letter. A string holds
 * an emoji as two units, and half of one leaves a text that cannot be made a picture for the Word file (encodeURIComponent refuses it).
 */
function cutBetweenLetters(text: string, index: number): number {
  const isFirstHalf = (unit: number) => unit >= 0xd800 && unit <= 0xdbff, isSecondHalf = (unit: number) => unit >= 0xdc00 && unit <= 0xdfff;
  return index > 0 && isFirstHalf(text.charCodeAt(index - 1)) && isSecondHalf(text.charCodeAt(index)) ? index - 1 : index;
}

/**
 * *words* on lines of *letters* letters each, broken at its spaces: as many lines as it needs, or with *lines* that many at most, and
 * what does not fit then ends in "…". A letter of two units counts as two letters, which is about the room an emoji takes, and is never
 * cut in half (cutBetweenLetters).
 */
function wrapped(words: string, letters: number, lines = Number.POSITIVE_INFINITY): string[] {
  const rows: string[] = [];
  let rest = words.trim();
  while (rest.length > letters && rows.length < lines - 1) {
    const space = rest.lastIndexOf(" ", letters);
    const cut = space > 0 ? space : cutBetweenLetters(rest, letters);
    rows.push(rest.slice(0, cut).trimEnd());
    rest = rest.slice(cut).trimStart();
  }
  rows.push(rest.length > letters ? `${rest.slice(0, cutBetweenLetters(rest, letters - 1)).trimEnd()}…` : rest);
  return rows;
}

/** A box of the chain chart, with the lines of its text as it is drawn and as it reads whole. */
interface ChainBox {
  x: number;
  width: number;
  fill: string;
  /** A criterion's colour down the left side of its own box. */
  band?: string;
  lines: ChainLine[];
  /** The box's whole text, shown when the box is pointed at. */
  title: string;
}

/** The width left for the text of a box that is *width* wide. */
const chainTextWidth = (width: number, banded: boolean) => width - 2 * CHAIN.padding - (banded ? CHAIN.bandWidth : 0);

/**
 * *lines* as a box draws them in *width*: each broken at its spaces into the lines it needs, and none cut. A report that is printed or
 * read in Word does not show a box's title, so a text cut here would be lost there.
 */
function chainLines(lines: ChainLine[], width: number): ChainLine[] {
  return lines.flatMap((each) => wrapped(each.text, lettersIn(chainTextWidth(width, false), each)).map((text) => ({ ...each, text })));
}

/** A box at *y* and *height* high, its lines as a block at mid height. */
function drawnChainBox({ x, width, fill, band, lines, title }: ChainBox, y: number, height: number): string[] {
  const firstLine = y + (height - CHAIN.linePitch * lines.length) / 2 + 13;
  const textX = x + CHAIN.padding + (band === undefined ? 0 : CHAIN.bandWidth);
  return [
    `<rect x="${place(x + 0.5)}" y="${place(y + 0.5)}" width="${place(width - 1)}" height="${place(height - 1)}" fill="${fill}" stroke="${REPORT_COLOURS.line}"><title>${escapeHtml(title)}</title></rect>`,
    ...(band === undefined ? [] : [block(x, y, CHAIN.bandWidth, height, band)]),
    ...lines.map((each, index) => label(textX, firstLine + index * CHAIN.linePitch, each.text, { strong: each.strong, muted: each.muted })),
  ];
}

/** An arrow straight down or straight to the right, its head at its end. */
function chainArrow(x1: number, y1: number, x2: number, y2: number): string[] {
  const head = CHAIN.arrowHead, goesDown = y2 > y1;
  const corners = goesDown ? [[x2, y2], [x2 - head / 2, y2 - head], [x2 + head / 2, y2 - head]] : [[x2, y2], [x2 - head, y2 - head / 2], [x2 - head, y2 + head / 2]];
  return [line(x1, y1, goesDown ? x2 : x2 - head, goesDown ? y2 - head : y2, REPORT_COLOURS.muted, ` stroke-width="1.5"`),
          `<polygon points="${corners.map(([x, y]) => `${place(x)},${place(y)}`).join(" ")}" fill="${REPORT_COLOURS.muted}"/>`];
}

/**
 * The rows of a chain in the drawings that hold them, in order: one drawing where they all fit in CHAIN_MOST_HEIGHT with the gaps between
 * them. Otherwise a drawing takes rows while they fit with room for an arrow that leads in at the top and one that leads on at the foot.
 * It always holds one row at least: a row higher than a drawing may be stands alone. The volume at the end (*endsInVolume*) is not left
 * alone in the last drawing where the criterion before it can come with it.
 */
function rowsByDrawing<Row>(rows: Row[], heightOf: (row: Row) => number, endsInVolume: boolean): Row[][] {
  // One drawing has no arrow that leads in or on, so the whole of its height is for the rows
  const heightOfAll = rows.reduce((sum, row) => sum + heightOf(row), 0) + CHAIN.rowGap * (rows.length - 1);
  if (heightOfAll <= CHAIN_MOST_HEIGHT) return [rows];
  const room = CHAIN_MOST_HEIGHT - 2 * CHAIN.rowGap;
  const drawings: Row[][] = [];
  let heightSoFar = 0;
  for (const row of rows) {
    const heightWithRow = heightSoFar + CHAIN.rowGap + heightOf(row);
    if (drawings.length === 0 || heightWithRow > room) {
      drawings.push([row]);
      heightSoFar = heightOf(row);
    } else {
      drawings[drawings.length - 1].push(row);
      heightSoFar = heightWithRow;
    }
  }
  const last = drawings[drawings.length - 1], before = drawings[drawings.length - 2];
  if (endsInVolume && last.length === 1 && before !== undefined && before.length > 1) last.unshift(before.pop()!);
  return drawings;
}

/**
 * The chain of criteria as a process, from the top down: the volume it starts with, then a row for each criterion, with what is set
 * for it in a box before its own and what its carving gives in a box after it, and at the end the volume it ends in (*end*; null
 * when there is none to show). An arrow leads the volume down from box to box. A line too long for its box goes on in the lines
 * under it, and the boxes of a row are as high as the one with the most lines. A criterion's name alone is cut, after two lines, where it
 * ends in "…"; the box's title holds it whole. *headings*: the names of the two columns beside the criteria, written over the first row
 * of criteria of each drawing.
 * A chain too long for one page is drawn in several drawings (rowsByDrawing), returned in order: the first is named *names.first*, each
 * further one *names.continued*, and an arrow at the foot of one and at the top of the next says that the chain goes on.
 */
export function chainCharts(names: { first: string; continued: string }, start: ChainVolume, steps: ChainStep[], end: ChainVolume | null,
                            headings: { inputs: string; outputs: string }): string[] {
  const centreX = CHAIN.sideWidth + CHAIN.columnGap, outputX = centreX + CHAIN.centreWidth + CHAIN.columnGap, middleX = centreX + CHAIN.centreWidth / 2;
  const wholeText = (lines: ChainLine[]) => lines.map(({ text }) => text).join(", ");
  const volumeBox = (volume: ChainVolume): ChainBox => {
    const lines: ChainLine[] = [{ text: volume.title, strong: true }, ...volume.lines.map((text, index) => ({ text, muted: index > 0 }))];
    return { x: centreX, width: CHAIN.centreWidth, fill: CHAIN_FILLS.volume, lines: chainLines(lines, CHAIN.centreWidth), title: wholeText(lines) };
  };
  const nameLetters = lettersIn(chainTextWidth(CHAIN.centreWidth, true), { strong: true });
  const rowOf = (step: ChainStep): ChainBox[] => [
    { x: 0, width: CHAIN.sideWidth, fill: CHAIN_FILLS.set, lines: chainLines(step.inputs, CHAIN.sideWidth), title: wholeText(step.inputs) },
    { x: centreX, width: CHAIN.centreWidth, fill: CHAIN_FILLS.criterion, band: step.colour, title: `${step.name}, ${step.mode}`,
      lines: [...wrapped(step.name, nameLetters, 2).map((text) => ({ text, strong: true })), { text: step.mode, muted: true }] },
    { x: outputX, width: CHAIN.sideWidth, fill: CHAIN_FILLS.volume, lines: chainLines(step.outputs, CHAIN.sideWidth), title: wholeText(step.outputs) },
  ];
  // The rows from the top down: the volume at the start, a row of three boxes for each criterion, the volume at the end
  const rows: ChainBox[][] = [[volumeBox(start)], ...steps.map(rowOf), ...(end === null ? [] : [[volumeBox(end)]])];
  const heightOfRow = (boxes: ChainBox[]) => chainBoxHeight(Math.max(...boxes.map(({ lines }) => lines.length)));
  const isOfCriterion = (boxes: ChainBox[]) => boxes.length === 3;
  const arrowDownTo = (y: number) => chainArrow(middleX, y - CHAIN.rowGap + CHAIN.arrowGap, middleX, y - CHAIN.arrowGap);

  const drawings = rowsByDrawing(rows, heightOfRow, end !== null);
  return drawings.map((rowsOfDrawing, drawing) => {
    const comesFromAbove = drawing > 0, goesOnBelow = drawing < drawings.length - 1;
    const firstOfCriteria = rowsOfDrawing.findIndex(isOfCriterion);
    const parts: string[] = [];
    // A drawing that goes on from the one before it starts with the arrow that leads in
    let y = comesFromAbove ? CHAIN.rowGap : 0;
    rowsOfDrawing.forEach((boxes, index) => {
      const height = heightOfRow(boxes), midHeight = y + height / 2;
      if (index > 0 || comesFromAbove) parts.push(...arrowDownTo(y));
      if (index === firstOfCriteria) parts.push(label(0, y - 8, headings.inputs, { muted: true }), label(outputX, y - 8, headings.outputs, { muted: true }));
      parts.push(...boxes.flatMap((box) => drawnChainBox(box, y, height)));
      if (isOfCriterion(boxes)) {
        parts.push(...chainArrow(CHAIN.sideWidth + CHAIN.arrowGap, midHeight, centreX - CHAIN.arrowGap, midHeight),
                   ...chainArrow(centreX + CHAIN.centreWidth + CHAIN.arrowGap, midHeight, outputX - CHAIN.arrowGap, midHeight));
      }
      y += height + CHAIN.rowGap;
    });
    // After the last row *y* is one gap under it: the room of the arrow that leads on, or nothing
    if (goesOnBelow) parts.push(...arrowDownTo(y));
    return svg(WIDTH, goesOnBelow ? y : y - CHAIN.rowGap, comesFromAbove ? names.continued : names.first, parts);
  });
}
